"""Orchestration d'un scan : marché → annonces candidates → évaluation → analyse IA → décisions."""

from __future__ import annotations

import dataclasses
import logging
from datetime import datetime, timedelta, timezone
from typing import Protocol

from .config import Config
from .models import Listing
from .negotiation import offer_message
from .pricing import CostSettings, Targets, evaluate, expected_resale_price, market_stats
from .scoring import Opportunity, apply_flags, compute_score, red_flags
from .storage import Store

log = logging.getLogger(__name__)

# Clés d'une [[searches]] qui remplacent les réglages globaux pour cette recherche.
COST_OVERRIDES = {f.name for f in dataclasses.fields(CostSettings)}
TARGET_OVERRIDES = {f.name for f in dataclasses.fields(Targets)}
MARKET_EXCLUDED = {"price_from", "price_to", "order", "status_ids"}


class Source(Protocol):
    def search(self, search: dict, pages: int = 1) -> list[Listing]: ...
    def enrich_sellers(self, listings: list[Listing]) -> None: ...


class Analyzer(Protocol):
    def analyze(self, opp: Opportunity) -> dict | None: ...


@dataclasses.dataclass
class SearchResult:
    name: str
    market_sample: int
    market_median: float | None
    opportunities: list[Opportunity]
    new_ids: set[int]


class Agent:
    def __init__(self, config: Config, source: Source, store: Store, analyzer: Analyzer | None = None):
        self.config = config
        self.source = source
        self.store = store
        self.analyzer = analyzer

    def _settings_for(self, search: dict) -> tuple[CostSettings, Targets]:
        costs = dataclasses.replace(
            self.config.costs, **{k: v for k, v in search.items() if k in COST_OVERRIDES}
        )
        targets = dataclasses.replace(
            self.config.targets, **{k: v for k, v in search.items() if k in TARGET_OVERRIDES}
        )
        return costs, targets

    def _refresh_market(self, search: dict) -> None:
        """Les comparables viennent d'une recherche SANS filtre de prix : sinon la médiane serait tirée vers le bas."""
        name = search["name"]
        last = self.store.last_market_scan(name)
        max_age = timedelta(hours=self.config.general.market_refresh_hours)
        if last and datetime.now(timezone.utc) - last < max_age:
            return
        market_query = {k: v for k, v in search.items() if k not in MARKET_EXCLUDED}
        market_query["order"] = "relevance"
        listings = self.source.search(market_query, pages=self.config.general.market_pages)
        log.info("[%s] %d annonces comparables relevées", name, len(listings))
        self.store.record(name, "market", listings)

    def scan_search(self, search: dict) -> SearchResult:
        name = search["name"]
        costs, targets = self._settings_for(search)

        self._refresh_market(search)
        stats = market_stats(self.store.market_prices(name))

        deal_query = dict(search)
        deal_query.setdefault("order", "newest_first")
        listings = self.source.search(deal_query, pages=int(search.get("pages", 1)))
        self.store.record(name, "deal", listings)
        log.info("[%s] %d annonces candidates", name, len(listings))

        opportunities = []
        for lst in listings:
            resale = expected_resale_price(stats, lst.condition, targets, search.get("resale_price"))
            opp = Opportunity(listing=lst, search_name=name, evaluation=evaluate(lst.price, resale, costs, targets))
            opportunities.append(opp)

        promising = [o for o in opportunities if o.decision in ("ACHETER", "NÉGOCIER")]
        if self.config.general.check_sellers and promising:
            self.source.enrich_sellers([o.listing for o in promising])

        for opp in opportunities:
            opp.flags = red_flags(opp.listing)
            apply_flags(opp)
            opp.score = compute_score(opp)

        return SearchResult(name, stats.sample_size if stats else 0, stats.median if stats else None, opportunities, set())

    def run(self) -> list[SearchResult]:
        results = [self.scan_search(s) for s in self.config.deal_searches()]
        all_opps = [o for r in results for o in r.opportunities]

        if self.analyzer and self.config.ai.enabled:
            candidates = sorted(
                (o for o in all_opps if o.decision in ("ACHETER", "NÉGOCIER")), key=lambda o: -o.score
            )[: self.config.ai.max_items_per_scan]
            for opp in candidates:
                opp.ai = self.analyzer.analyze(opp)
                apply_flags(opp)
                opp.score = compute_score(opp)

        for result in results:
            for opp in result.opportunities:
                opp.message = offer_message(opp)
                is_new = self.store.save_decision(
                    opp.listing, result.name, opp.decision, opp.score, opp.evaluation.offer_price
                )
                if is_new:
                    result.new_ids.add(opp.listing.id)
            result.opportunities.sort(key=lambda o: -o.score)
        return results
