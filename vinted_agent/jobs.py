"""Tâches de fond de l'application : étude de marché et surveillance des bonnes affaires.

Chaque tâche tourne dans son propre fil d'exécution, relit la configuration à chaque passage
(les réglages modifiés dans l'interface s'appliquent tout de suite) et reprend automatiquement
au redémarrage de l'application si elle était active.
"""

from __future__ import annotations

import json
import logging
import threading
import traceback
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from .agent import Agent
from .config import Config
from .market_study import StudyStore
from .notify import notify
from .scoring import Opportunity
from .storage import Store

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def serialize_opportunity(opp: Opportunity) -> dict:
    lst, ev = opp.listing, opp.evaluation
    return {
        "id": lst.id,
        "niche": opp.search_name,
        "title": lst.title,
        "url": lst.url,
        "photo_url": lst.photo_url,
        "price": lst.price,
        "brand": lst.brand,
        "size": lst.size,
        "condition": lst.condition,
        "favourites": lst.favourite_count,
        "listed_at": lst.listed_at.isoformat() if lst.listed_at else None,
        "seller": {
            "login": lst.seller.login,
            "rating": round(lst.seller.feedback_reputation * 5, 1) if lst.seller.feedback_reputation is not None else None,
            "reviews": lst.seller.feedback_count,
        },
        "decision": opp.decision,
        "score": opp.score,
        "resale_price": ev.resale_price,
        "total_cost": ev.total_cost,
        "profit": ev.profit,
        "roi": ev.roi,
        "max_price": ev.max_price,
        "offer_price": ev.offer_price,
        "offer_profit": ev.offer_profit,
        "reason": ev.reason,
        "flags": opp.flags,
        "ai": opp.ai,
        "message": opp.message,
    }


@dataclass
class JobState:
    running: bool = False
    busy: bool = False  # un passage est en cours
    progress: str = ""
    last_run: str | None = None
    next_run: str | None = None
    last_error: str | None = None
    last_summary: str = ""


class Job:
    def __init__(self, name: str, interval: Callable[[], float], work: Callable[["Job"], str], on_change: Callable[[], None]):
        self.name = name
        self.interval = interval  # minutes, relu à chaque cycle
        self.work = work
        self.on_change = on_change
        self.state = JobState()
        self._stop = threading.Event()
        self._wake = threading.Event()  # « lancer maintenant » pendant l'attente entre deux passages
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self, loop: bool = True) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                if loop and not self.state.running:
                    self.state.running = True
                    self.on_change()
                return False
            self._stop.clear()
            self._wake.clear()
            self.state.running = loop
            self._thread = threading.Thread(target=self._run, args=(loop,), name=self.name, daemon=True)
            self._thread.start()
        self.on_change()
        return True

    def stop(self) -> None:
        self.state.running = False
        self.state.next_run = None
        self._stop.set()
        self._wake.set()
        self.on_change()

    def run_now(self) -> None:
        """Lance un passage tout de suite : réveille la boucle, ou fait un passage unique."""
        if self._thread and self._thread.is_alive():
            self._wake.set()
        else:
            self.start(loop=False)

    def set_progress(self, text: str) -> None:
        self.state.progress = text

    def _run(self, loop: bool) -> None:
        while True:
            self.state.busy = True
            self.state.last_error = None
            try:
                self.state.last_summary = self.work(self) or ""
            except Exception as exc:  # une erreur ne doit jamais arrêter l'application
                log.error("Tâche %s : %s\n%s", self.name, exc, traceback.format_exc())
                self.state.last_error = str(exc)
            finally:
                self.state.busy = False
                self.state.progress = ""
                self.state.last_run = _now().isoformat()
            if not loop or not self.state.running:
                break
            wait = max(1.0, float(self.interval())) * 60
            self.state.next_run = (_now() + timedelta(seconds=wait)).isoformat()
            self._wake.clear()
            self._wake.wait(wait)
            if self._stop.is_set():
                break
        self.state.next_run = None
        self.on_change()


class JobManager:
    def __init__(self, data_dir: Path, load_config: Callable[[], Config], source_factory: Callable[[Config], object]):
        self.data_dir = Path(data_dir)
        self.db_path = self.data_dir / "vinted.db"
        self.state_file = self.data_dir / "etat.json"
        self.load_config = load_config
        self.source_factory = source_factory
        self.source_lock = threading.Lock()  # une seule série de requêtes Vinted à la fois
        self.study = Job("etude", lambda: self.load_config().study.interval_minutes, self._study_pass, self._save_state)
        self.deals = Job("affaires", lambda: self.load_config().general.deals_interval_minutes, self._deals_pass, self._save_state)

    # --- état persistant -----------------------------------------------------

    def _save_state(self) -> None:
        try:
            self.state_file.write_text(
                json.dumps({"etude": self.study.state.running, "affaires": self.deals.state.running}), encoding="utf-8"
            )
        except OSError:
            pass

    def resume(self) -> None:
        """Relance les tâches qui tournaient lors de la dernière fermeture."""
        try:
            saved = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if saved.get("etude"):
            self.study.start()
        if saved.get("affaires"):
            self.deals.start()

    def status(self) -> dict:
        return {"etude": asdict(self.study.state), "affaires": asdict(self.deals.state)}

    # --- passages ------------------------------------------------------------

    def _study_pass(self, job: Job) -> str:
        config = self.load_config()
        niches = config.study_niches()
        store = Store(self.db_path)
        study = StudyStore(store.conn)
        gone_total = 0
        try:
            with self.source_lock:
                source = self.source_factory(config)
                for i, niche in enumerate(niches, 1):
                    if job._stop.is_set():
                        break
                    job.set_progress(f"{niche['name']} ({i}/{len(niches)})")
                    query = {k: v for k, v in niche.items()
                             if k not in ("name", "price_to", "status_ids", "etude", "affaires") and v not in (None, "")}
                    query["order"] = "newest_first"
                    listings = [l for l in source.search(query, pages=config.study.pages) if not l.promoted]
                    gone_total += study.observe(niche["name"], listings, _now())
        finally:
            store.close()
        return f"{len(niches)} niches relevées, {gone_total} vente(s) détectée(s)"

    def _deals_pass(self, job: Job) -> str:
        config = self.load_config()
        searches = config.deal_searches()
        if not searches:
            return "Aucune niche n'est surveillée pour les bonnes affaires (Réglages → Mes niches)."
        store = Store(self.db_path)
        try:
            analyzer = None
            if config.ai.enabled:
                try:
                    from .ai import ClaudeAnalyzer

                    analyzer = ClaudeAnalyzer(model=config.ai.model, effort=config.ai.effort)
                except Exception as exc:
                    log.warning("Analyse IA indisponible : %s", exc)
            job.set_progress(f"{len(searches)} niche(s) en cours d'analyse")
            with self.source_lock:
                results = Agent(config, self.source_factory(config), store, analyzer).run()
            good = 0
            for result in results:
                for opp in result.opportunities:
                    if opp.decision == "IGNORER":
                        continue
                    store.save_deal(opp.listing.id, result.name, opp.decision, opp.score, serialize_opportunity(opp))
                    if opp.decision in ("ACHETER", "NÉGOCIER"):
                        good += 1
                        if (opp.listing.id in result.new_ids and config.general.notify_url
                                and opp.score >= config.general.notify_min_score):
                            notify(config.general.notify_url, opp)
            return f"{good} bonne(s) affaire(s) sur {len(searches)} niche(s)"
        finally:
            store.close()
