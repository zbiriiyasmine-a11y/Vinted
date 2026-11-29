"""Étude de marché : quelles niches se vendent le plus, à quel prix et à quelle vitesse.

Vinted ne publie pas ses ventes. On les mesure donc par observation répétée :

1. À chaque passage, on relève les annonces les plus récentes de chaque niche (tri « plus récentes »).
2. Les numéros d'annonce Vinted augmentent avec le temps : les résultats couvrent donc toutes les
   annonces dont le numéro est supérieur au plus petit numéro renvoyé (la « fenêtre »).
3. Une annonce déjà vue, dans la fenêtre, mais absente des nouveaux résultats a disparu :
   elle a été vendue (ou, plus rarement, retirée par le vendeur).

On s'appuie sur les numéros plutôt que sur l'heure de publication, que les réponses de Vinted
ne contiennent pas toujours.

Après quelques jours de passages réguliers, on obtient pour chaque niche : ventes estimées par jour,
délai de vente, prix des articles vendus et marge possible entre achat bas et revente.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from .models import Listing

# Niches de départ, choisies d'après les tendances publiques de la revente sur Vinted (2025-2026).
# Ce sont des hypothèses à vérifier : l'étude dira lesquelles tiennent leurs promesses.
DEFAULT_NICHES: list[dict] = [
    {"name": "Jeans Levi's 501", "search_text": "levis 501", "price_from": 8},
    {"name": "Polos Ralph Lauren", "search_text": "polo ralph lauren", "price_from": 8},
    {"name": "Pulls Ralph Lauren", "search_text": "pull ralph lauren", "price_from": 10},
    {"name": "Vestes Carhartt", "search_text": "veste carhartt", "price_from": 15},
    {"name": "Doudounes The North Face", "search_text": "the north face nuptse", "price_from": 30},
    {"name": "Polaires Patagonia", "search_text": "patagonia polaire", "price_from": 15},
    {"name": "Vestes Barbour", "search_text": "barbour veste", "price_from": 30},
    {"name": "Sweats Stüssy", "search_text": "stussy sweat", "price_from": 15},
    {"name": "Vestes Adidas vintage", "search_text": "veste adidas vintage", "price_from": 10},
    {"name": "Survêtements Nike vintage", "search_text": "veste nike vintage", "price_from": 10},
    {"name": "Nike Air Force 1", "search_text": "nike air force 1", "price_from": 15},
    {"name": "New Balance 550/574", "search_text": "new balance 550", "price_from": 20},
    {"name": "Adidas Samba", "search_text": "adidas samba", "price_from": 20},
    {"name": "Polos Lacoste", "search_text": "polo lacoste", "price_from": 8},
    {"name": "Sweats Tommy Hilfiger", "search_text": "sweat tommy hilfiger", "price_from": 8},
    {"name": "Sézane", "search_text": "sezane", "price_from": 15},
    {"name": "Maje", "search_text": "maje", "price_from": 15},
    {"name": "Sacs Polène", "search_text": "polene sac", "price_from": 80},
    {"name": "LEGO", "search_text": "lego", "price_from": 10},
    {"name": "Arc'teryx", "search_text": "arcteryx", "price_from": 30},
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS study_listings (
    niche       TEXT    NOT NULL,
    listing_id  INTEGER NOT NULL,
    title       TEXT,
    price       REAL    NOT NULL,
    brand       TEXT,
    condition   TEXT,
    favourites  INTEGER,
    listed_at   TEXT,
    first_seen  TEXT    NOT NULL,
    last_seen   TEXT    NOT NULL,
    gone_at     TEXT,
    PRIMARY KEY (niche, listing_id)
);
CREATE TABLE IF NOT EXISTS study_runs (
    niche        TEXT NOT NULL,
    run_at       TEXT NOT NULL,
    window_start TEXT,                 -- plus petit numéro d'annonce couvert
    returned     INTEGER NOT NULL
);
"""


class Source(Protocol):
    def search(self, search: dict, pages: int = 1) -> list[Listing]: ...


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _window_min_id(ids: list[int]) -> int | None:
    """Plus petit numéro couvert par un passage.

    Quelques annonces anciennes « remontées » (boost) peuvent se glisser dans les résultats récents :
    on écarte les 5 % de numéros les plus bas pour qu'elles n'élargissent pas la fenêtre à tort.
    """
    if not ids:
        return None
    ordered = sorted(ids)
    if len(ordered) < 20:
        return ordered[0]
    return ordered[len(ordered) // 20]


class StudyStore:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.executescript(SCHEMA)

    def observe(self, niche: str, listings: list[Listing], now: datetime) -> int:
        """Enregistre un passage et marque les annonces disparues. Renvoie le nombre de disparitions."""
        window_min_id = _window_min_id([l.id for l in listings])
        now_s = _iso(now)
        seen_ids = {l.id for l in listings}

        for l in listings:
            self.conn.execute(
                """INSERT INTO study_listings
                   (niche, listing_id, title, price, brand, condition, favourites, listed_at, first_seen, last_seen)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(niche, listing_id) DO UPDATE SET
                     price = excluded.price, favourites = excluded.favourites,
                     last_seen = excluded.last_seen, gone_at = NULL""",
                (niche, l.id, l.title, l.price, l.brand, l.condition, l.favourite_count,
                 _iso(l.listed_at) if l.listed_at else None, now_s, now_s),
            )

        gone = 0
        if window_min_id is not None:
            # Seules les annonces de la fenêtre couverte par ce passage peuvent être déclarées disparues.
            candidates = self.conn.execute(
                """SELECT listing_id FROM study_listings
                   WHERE niche = ? AND gone_at IS NULL AND listing_id >= ? AND last_seen < ?""",
                (niche, window_min_id, now_s),
            ).fetchall()
            for (lid,) in candidates:
                if lid not in seen_ids:
                    self.conn.execute(
                        "UPDATE study_listings SET gone_at = ? WHERE niche = ? AND listing_id = ?",
                        (now_s, niche, lid),
                    )
                    gone += 1

        self.conn.execute(
            "INSERT INTO study_runs VALUES (?, ?, ?, ?)",
            (niche, now_s, str(window_min_id) if window_min_id is not None else None, len(listings)),
        )
        self.conn.commit()
        return gone

    def rows(self, niche: str) -> list[sqlite3.Row]:
        self.conn.row_factory = sqlite3.Row
        try:
            return self.conn.execute("SELECT * FROM study_listings WHERE niche = ?", (niche,)).fetchall()
        finally:
            self.conn.row_factory = None

    def runs(self, niche: str) -> list[tuple]:
        return self.conn.execute(
            "SELECT run_at, window_start, returned FROM study_runs WHERE niche = ? ORDER BY run_at", (niche,)
        ).fetchall()


@dataclass
class NicheStats:
    name: str
    runs: int
    observed_days: float
    active: int  # annonces encore en ligne lors du dernier passage
    sold: int  # annonces disparues pendant l'étude
    new_per_day: float | None
    sold_per_day: float | None
    sell_through: float | None  # part des annonces suivies qui ont été vendues
    median_hours_to_sell: float | None
    sold_median_price: float | None
    active_median_price: float | None
    buy_price_p25: float | None  # prix d'achat « bas » réaliste (1er quartile des annonces en ligne)
    margin_room: float | None  # (prix vendu médian − prix bas) / prix vendu médian
    score: int = 0
    verdict: str = ""
    comment: str = ""


def _quartile(values: list[float], q: int) -> float | None:
    if len(values) < 4:
        return None
    return statistics.quantiles(sorted(values), n=4, method="inclusive")[q - 1]


def compute_stats(store: StudyStore, niche: str) -> NicheStats:
    rows = store.rows(niche)
    runs = store.runs(niche)
    first_run = _dt(runs[0][0]) if runs else None
    last_run = _dt(runs[-1][0]) if runs else None
    days = ((last_run - first_run).total_seconds() / 86400) if first_run and last_run else 0.0

    active_rows = [r for r in rows if r["gone_at"] is None and r["last_seen"] == runs[-1][0]] if runs else []
    sold_rows = [r for r in rows if r["gone_at"]]

    # Annonces « suivables » : apparues après le premier passage, donc observées depuis leur début.
    first_s = runs[0][0] if runs else None
    tracked = [r for r in rows if first_s and r["first_seen"] > first_s]
    tracked_ids = {r["listing_id"] for r in tracked}
    tracked_sold = [r for r in tracked if r["gone_at"]]

    # Délai de vente : depuis la publication si on la connaît, sinon depuis la première observation
    # (seulement pour les annonces apparues pendant l'étude, sinon le délai serait sous-estimé).
    hours = []
    for r in sold_rows:
        start = _dt(r["listed_at"]) or (_dt(r["first_seen"]) if r["listing_id"] in tracked_ids else None)
        if start:
            hours.append(max(0.0, (_dt(r["gone_at"]) - start).total_seconds() / 3600))
    sold_prices = [r["price"] for r in sold_rows]
    active_prices = [r["price"] for r in active_rows]

    sold_median = statistics.median(sold_prices) if len(sold_prices) >= 3 else None
    p25 = _quartile(active_prices, 1)
    margin = (sold_median - p25) / sold_median if sold_median and p25 is not None else None

    enough_time = days >= 0.5
    return NicheStats(
        name=niche,
        runs=len(runs),
        observed_days=round(days, 2),
        active=len(active_rows),
        sold=len(sold_rows),
        new_per_day=round(len(tracked) / days, 1) if enough_time else None,
        sold_per_day=round(len(sold_rows) / days, 1) if enough_time else None,
        sell_through=round(len(tracked_sold) / len(tracked), 3) if len(tracked) >= 10 else None,
        median_hours_to_sell=round(statistics.median(hours), 1) if len(hours) >= 3 else None,
        sold_median_price=round(sold_median, 2) if sold_median else None,
        active_median_price=round(statistics.median(active_prices), 2) if active_prices else None,
        buy_price_p25=round(p25, 2) if p25 is not None else None,
        margin_room=round(margin, 3) if margin is not None else None,
    )


def rate(stats: NicheStats) -> NicheStats:
    """Score 0-100 et recommandation. Une bonne niche se vend vite, beaucoup, et laisse une marge."""
    if stats.sold_per_day is None or stats.runs < 3 or stats.observed_days < 1:
        stats.verdict = "DONNÉES INSUFFISANTES"
        stats.comment = "Continue l'étude : il faut plusieurs passages sur au moins une journée."
        return stats
    volume = min(math.log10(1 + stats.sold_per_day) / math.log10(1 + 200), 1)  # 200 ventes/jour = maximum
    speed = 0.0
    if stats.median_hours_to_sell is not None:
        speed = max(0.0, 1 - stats.median_hours_to_sell / 168)  # vendu en moins d'une semaine
    sell_through = min(stats.sell_through or 0, 0.6) / 0.6
    margin = max(0.0, min(stats.margin_room or 0, 0.6)) / 0.6
    ticket = min((stats.sold_median_price or 0) / 60, 1)  # un panier plus élevé = plus de bénéfice par vente

    stats.score = round(100 * (0.30 * volume + 0.20 * speed + 0.15 * sell_through + 0.25 * margin + 0.10 * ticket))

    reasons = []
    if volume >= 0.6:
        reasons.append("fort volume de ventes")
    if speed >= 0.7:
        reasons.append("ventes rapides")
    if margin >= 0.5:
        reasons.append("bon écart entre prix bas et prix de vente")
    if (stats.margin_room or 0) < 0.15:
        reasons.append("marge faible : prix trop homogènes")
    if (stats.sell_through or 0) < 0.1:
        reasons.append("beaucoup d'annonces restent invendues")

    if stats.sold < 5:
        stats.verdict = "ÉVITER"
        stats.comment = f"Presque aucune vente en {stats.observed_days:g} jour(s) d'observation".replace(".", ",")
        return stats
    if stats.score >= 60:
        stats.verdict = "SE CONCENTRER"
    elif stats.score >= 40:
        stats.verdict = "À TESTER"
    else:
        stats.verdict = "ÉVITER"
    stats.comment = ", ".join(reasons).capitalize() if reasons else "Profil moyen"
    return stats


def run_study(source: Source, store: StudyStore, niches: list[dict], pages: int, now: datetime | None = None) -> dict[str, int]:
    """Un passage sur toutes les niches. Renvoie le nombre de disparitions détectées par niche."""
    now = now or datetime.now(timezone.utc)
    result = {}
    for niche in niches:
        # L'étude porte sur tout le marché de la niche : pas de prix maximum ni de filtre d'état.
        query = {k: v for k, v in niche.items() if k not in ("name", "price_to", "status_ids")}
        query["order"] = "newest_first"
        # Les annonces sponsorisées sont anciennes et remontées artificiellement : hors étude.
        listings = [l for l in source.search(query, pages=pages) if not l.promoted]
        result[niche["name"]] = store.observe(niche["name"], listings, now)
    return result


def ranking(store: StudyStore, niches: list[dict]) -> list[NicheStats]:
    order = {"SE CONCENTRER": 0, "À TESTER": 1, "ÉVITER": 2, "DONNÉES INSUFFISANTES": 3}
    stats = [rate(compute_stats(store, n["name"])) for n in niches]
    return sorted(stats, key=lambda s: (order[s.verdict], -s.score))
