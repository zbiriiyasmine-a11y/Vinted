"""Ligne de commande : `python -m vinted_agent scan|watch|demo`."""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from .agent import Agent
from .config import load_config
from .notify import notify
from .report import write_csv, write_html
from .storage import Store

log = logging.getLogger("vinted_agent")


def _make_analyzer(config):
    if not config.ai.enabled:
        return None
    try:
        from .ai import ClaudeAnalyzer

        return ClaudeAnalyzer(model=config.ai.model, effort=config.ai.effort)
    except ImportError:
        log.warning("Paquet « anthropic » absent : analyse IA désactivée (pip install -r requirements.txt)")
        return None


def _scan_once(config, source, store, analyzer, out_dir: Path, notify_new: bool) -> None:
    results = Agent(config, source, store, analyzer).run()
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    html_path = write_html(results, out_dir / f"rapport-{stamp}.html")
    write_html(results, out_dir / "dernier-rapport.html")
    csv_path = write_csv(results, out_dir / f"rapport-{stamp}.csv")

    good = [o for r in results for o in r.opportunities if o.decision in ("ACHETER", "NÉGOCIER")]
    print(f"\n{len(good)} opportunité(s) — rapport : {html_path}  ·  CSV : {csv_path}")
    for opp in good[:10]:
        ev = opp.evaluation
        conseil = f"offrir {ev.offer_price:.2f} €" if ev.offer_price else "acheter"
        gain = ev.offer_profit if ev.offer_price else ev.profit
        print(f"  [{opp.score:3d}] {opp.decision:9s} {opp.listing.price:7.2f} € → bénéfice {gain:6.2f} €"
              f"  ({conseil})  {opp.listing.title[:50]}  {opp.listing.url}")

    if notify_new and config.general.notify_url:
        new_ids = set().union(*(r.new_ids for r in results))
        for opp in good:
            if opp.listing.id in new_ids and opp.score >= config.general.notify_min_score:
                notify(config.general.notify_url, opp)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vinted_agent", description="Agent d'analyse d'offres Vinted pour l'achat-revente")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Un scan unique et un rapport")
    p_scan.add_argument("-c", "--config", default="config.toml")

    p_watch = sub.add_parser("watch", help="Scan en boucle, alerte sur les nouvelles affaires")
    p_watch.add_argument("-c", "--config", default="config.toml")
    p_watch.add_argument("-i", "--interval", type=float, default=20, help="minutes entre deux scans (défaut : 20)")

    p_demo = sub.add_parser("demo", help="Démonstration hors ligne sur des annonces d'exemple")
    p_demo.add_argument("-c", "--config", default=str(Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "demo.toml"))
    p_demo.add_argument("-o", "--out", default="rapports-demo")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(levelname)s %(message)s")

    config = load_config(args.config)

    if args.command == "demo":
        from .demo import FixtureSource

        config.ai.enabled = config.ai.enabled and bool(os.environ.get("ANTHROPIC_API_KEY"))
        store = Store(":memory:")
        _scan_once(config, FixtureSource(), store, _make_analyzer(config), Path(args.out), notify_new=False)
        return 0

    from .client import VintedBlocked, VintedClient

    client = VintedClient(config.general.domain, config.general.request_delay_seconds)
    store = Store(config.general.db_path)
    analyzer = _make_analyzer(config)
    out_dir = Path(config.general.report_dir)
    try:
        if args.command == "scan":
            _scan_once(config, client, store, analyzer, out_dir, notify_new=True)
            return 0
        while True:
            try:
                _scan_once(config, client, store, analyzer, out_dir, notify_new=True)
            except VintedBlocked as exc:
                log.error("%s — nouvelle tentative au prochain cycle", exc)
            log.info("Prochain scan dans %.0f min (Ctrl+C pour arrêter)", args.interval)
            time.sleep(args.interval * 60)
    except VintedBlocked as exc:
        log.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        return 0
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())
