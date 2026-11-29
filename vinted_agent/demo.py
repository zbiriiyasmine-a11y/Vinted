"""Source de données hors ligne : rejoue des annonces enregistrées (tests et démonstration)."""

from __future__ import annotations

import json
from pathlib import Path

from .models import Listing

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


class FixtureSource:
    def __init__(self, market_file: Path | None = None, deals_file: Path | None = None, domain: str = "www.vinted.fr"):
        self.market = self._load(market_file or FIXTURES / "market.json", domain)
        self.deals = self._load(deals_file or FIXTURES / "deals.json", domain)
        self.calls: list[dict] = []

    @staticmethod
    def _load(path: Path, domain: str) -> list[Listing]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [Listing.from_api(item, domain) for item in data["items"]]

    def search(self, search: dict, pages: int = 1) -> list[Listing]:
        self.calls.append(search)
        if search.get("order") == "relevance":
            return list(self.market)
        price_to = search.get("price_to")
        return [l for l in self.deals if price_to is None or l.price <= float(price_to)]

    def enrich_sellers(self, listings: list[Listing]) -> None:
        return None
