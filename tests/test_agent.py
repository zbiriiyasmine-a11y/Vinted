import json
from pathlib import Path

import pytest

from vinted_agent.agent import Agent
from vinted_agent.client import VintedClient
from vinted_agent.config import load_config
from vinted_agent.demo import FixtureSource
from vinted_agent.models import Listing, Seller
from vinted_agent.negotiation import bundles, offer_message
from vinted_agent.pricing import (
    CostSettings,
    Targets,
    evaluate,
    expected_resale_price,
    market_stats,
    max_buy_price,
    total_cost,
)
from vinted_agent.report import write_csv, write_html
from vinted_agent.scoring import Opportunity, apply_flags, red_flags
from vinted_agent.storage import Store

FIXTURES = Path(__file__).parent / "fixtures"
COSTS = CostSettings(inbound_shipping=4.0, packaging_cost=0.5)
TARGETS = Targets(min_profit=8.0, min_roi=0.4)


# --- modèle ----------------------------------------------------------------

def test_listing_parses_field_variants():
    item = Listing.from_api({
        "id": 3, "title": "C", "price": None, "total_item_price": {"amount": "20.5"},
        "brand": {"title": "Carhartt"}, "size": {"title": "M"}, "condition": "Bon état",
        "favorites_count": 4, "created_at": "2026-11-20T10:00:00Z",
    })
    assert (item.price, item.brand, item.size, item.condition, item.favourite_count) == (20.5, "Carhartt", "M", "Bon état", 4)
    assert item.listed_at.year == 2026
    bare = Listing.from_api({"id": 4, "title": "D", "price": "5"})
    assert bare.listed_at is None and bare.brand == ""


def test_listing_parses_both_price_formats():
    a = Listing.from_api({"id": 1, "title": "A", "price": {"amount": "12.5", "currency_code": "EUR"}, "url": "/items/1"})
    b = Listing.from_api({"id": 2, "title": "B", "price": "7,00"})
    assert a.price == 12.5 and a.url == "https://www.vinted.fr/items/1"
    assert b.price == 7.0 and b.url.endswith("/items/2")


# --- calculs de prix --------------------------------------------------------

def test_market_stats_ignores_outliers():
    stats = market_stats([30, 32, 35, 38, 40, 40, 42, 45, 500, 1])
    assert stats.median == 39.0
    assert stats.sample_size == 8


def test_market_stats_needs_enough_data():
    assert market_stats([10, 12]) is None


def test_total_cost_includes_fees():
    # 20 + (0,70 + 5 % × 20) + 4 + 0,50
    assert total_cost(20, COSTS) == 26.2


def test_max_buy_price_meets_both_targets():
    resale = 40.0
    p = max_buy_price(resale, COSTS, TARGETS)
    cost = total_cost(p, COSTS)
    assert resale - cost >= TARGETS.min_profit
    assert (resale - cost) / cost >= TARGETS.min_roi - 1e-9
    # 0,50 € de plus casse au moins un des deux objectifs
    cost_above = total_cost(p + 0.5, COSTS)
    assert resale - cost_above < TARGETS.min_profit or (resale - cost_above) / cost_above < TARGETS.min_roi


def test_evaluate_decisions():
    assert evaluate(10, 40, COSTS, TARGETS).decision == "ACHETER"
    nego = evaluate(26, 40, COSTS, TARGETS)
    assert nego.decision == "NÉGOCIER"
    assert nego.offer_price < 26 and nego.offer_profit >= TARGETS.min_profit
    assert evaluate(60, 40, COSTS, TARGETS).decision == "IGNORER"
    assert evaluate(10, None, COSTS, TARGETS).decision == "À VÉRIFIER"


def test_resale_override_and_condition():
    stats = market_stats([40] * 10)
    assert expected_resale_price(stats, "Très bon état", TARGETS) == 34.0
    assert expected_resale_price(stats, "Satisfaisant", TARGETS) < 34.0
    assert expected_resale_price(stats, "Très bon état", TARGETS, override=50) == 50.0


# --- signaux d'alerte -------------------------------------------------------

def _listing(**kw):
    base = dict(id=1, title="Levi's 501", price=10.0, seller=Seller(id=1, feedback_reputation=0.98, feedback_count=30))
    base.update(kw)
    return Listing(**base)


def test_red_flags_detect_fakes_defects_and_bad_sellers():
    assert any("Authenticité" in f for f in red_flags(_listing(title="Jean type Levi's")))
    assert any("Défaut" in f for f in red_flags(_listing(description="Petite tâche sur la jambe")))
    assert any("mal noté" in f for f in red_flags(_listing(seller=Seller(id=2, feedback_reputation=0.6, feedback_count=5))))
    assert red_flags(_listing()) == []


def test_suspicious_good_deal_needs_checking():
    opp = Opportunity(_listing(title="Réplique Levi's"), "s", evaluate(10, 40, COSTS, TARGETS))
    opp.flags = red_flags(opp.listing)
    apply_flags(opp)
    assert opp.decision == "À VÉRIFIER"


# --- négociation ------------------------------------------------------------

def test_offer_message_and_bundles():
    seller = Seller(id=7, login="marie")
    a = Opportunity(_listing(id=1, title="A", price=26, seller=seller), "s", evaluate(26, 40, COSTS, TARGETS))
    b = Opportunity(_listing(id=2, title="B", price=10, seller=seller), "s", evaluate(10, 40, COSTS, TARGETS))
    assert "€ ?" in offer_message(a) and "," in offer_message(a)
    found = bundles([a, b])
    assert len(found) == 1 and found[0]["count"] == 2
    assert found[0]["target_price"] < a.evaluation.offer_price + 10


# --- client -----------------------------------------------------------------

def test_client_builds_search_params():
    params = VintedClient.build_params(
        {"search_text": "levis 501", "price_to": 25, "brand_ids": [255, 10], "name": "ignoré"}, page=2
    )
    assert params == {"page": 2, "per_page": 96, "search_text": "levis 501", "price_to": 25,
                      "attribute_ids[brand]": "255,10", "brand_ids": "255,10"}


# --- scénario complet -------------------------------------------------------

def test_full_scan_with_fixtures(tmp_path):
    config = load_config(FIXTURES / "demo.toml")
    source = FixtureSource()
    store = Store(tmp_path / "t.db")
    results = Agent(config, source, store).run()

    # La recherche de comparables ne doit pas reprendre le filtre de prix maximum.
    market_call = next(c for c in source.calls if c.get("order") == "relevance")
    assert "price_to" not in market_call

    opps = {o.listing.id: o for o in results[0].opportunities}
    assert opps[1].decision == "ACHETER"
    assert opps[6].decision == "À VÉRIFIER"  # « type Levi's »
    assert opps[5].decision == "À VÉRIFIER"  # tache mentionnée
    assert opps[7].decision == "IGNORER"
    scores = [o.score for o in results[0].opportunities]
    assert scores == sorted(scores, reverse=True)
    assert results[0].new_ids == set(opps)

    # Second scan : rien de nouveau.
    again = Agent(config, source, store).run()
    assert again[0].new_ids == set()

    html_file = write_html(results, tmp_path / "r.html")
    csv_file = write_csv(results, tmp_path / "r.csv")
    assert "Lot possible chez marie_vintage" in html_file.read_text(encoding="utf-8")
    assert len(csv_file.read_text(encoding="utf-8-sig").splitlines()) == 1 + len(opps)


def test_example_config_is_valid():
    config = load_config(Path(__file__).parent.parent / "config.example.toml")
    assert len(config.searches) == 2 and config.ai.model == "claude-opus-5-5"


def test_config_rejects_unknown_keys(tmp_path):
    bad = tmp_path / "bad.toml"
    bad.write_text('[targets]\nmin_profitt = 3\n[[searches]]\nname="x"\nsearch_text="y"\n')
    with pytest.raises(ValueError, match="min_profitt"):
        load_config(bad)


# --- diagnostic --------------------------------------------------------------

class _FakeResponse:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self._payload = status, payload or {}
        self.headers = headers or {"X-Anon-Id": "anon-test"}
        self.text = ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code} Client Error", response=self)


def test_diagnostic_against_fake_site(tmp_path, monkeypatch, capsys):
    from vinted_agent import diagnostic

    deals = json.loads((FIXTURES / "deals.json").read_text(encoding="utf-8"))
    deals["items"].sort(key=lambda i: -i["id"])

    def fake_get(self, url, params=None, timeout=None, headers=None):
        if url.endswith("/svc-catalogue/items"):
            return _FakeResponse(200, deals)
        if "/api/v2/users/" in url:
            return _FakeResponse(200, {"user": {"login": "x", "feedback_reputation": 0.96, "feedback_count": 12}})
        return _FakeResponse(200)

    monkeypatch.setattr("requests.Session.get", fake_get)
    out = tmp_path / "diag.json"
    code = diagnostic.run_diagnostic("www.vinted.fr", 0, "levis 501", out)
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert "Tout est prêt" in printed and json.loads(out.read_text(encoding="utf-8"))["items"]


def test_diagnostic_reports_block(monkeypatch, tmp_path, capsys):
    from vinted_agent import diagnostic

    monkeypatch.setattr("requests.Session.get", lambda *a, **k: _FakeResponse(403))
    assert diagnostic.run_diagnostic("www.vinted.fr", 0, "x", tmp_path / "d.json") == 1
    assert "bloque" in capsys.readouterr().out



# --- nouvelle adresse de recherche (septembre 2026) ---------------------------

NEW_FORMAT_ITEM = {
    "content_source": "search_items", "favourite_count": 12, "id": 10006336415, "is_favourite": False,
    "item_box": {"accessibility_label": "Jean Levi's 501 W32, Brand: Levi's, Condition: Very good, 18,50 €, 20,13 €",
                 "first_line": "Levi's", "second_line": "Very good", "item_id": 10006336415},
    "photo": {"full_size_url": "https://images.vinted.net/full.jpg",
              "thumbnails": [{"url": "https://images.vinted.net/small.jpg", "width": 150},
                             {"url": "https://images.vinted.net/big.jpg", "width": 800}]},
}


def test_parses_new_catalogue_format():
    item = Listing.from_api(NEW_FORMAT_ITEM)
    assert item.price == 18.5 and item.title == "Jean Levi's 501 W32"
    assert item.brand == "Levi's" and item.condition == "Very good" and item.favourite_count == 12
    assert item.photo_url == "https://images.vinted.net/full.jpg"
    assert item.url == "https://www.vinted.fr/items/10006336415" and not item.promoted
    promoted = Listing.from_api(dict(NEW_FORMAT_ITEM, content_source="search_promoted_items", id=5))
    assert promoted.promoted


def test_client_uses_api_host_with_session(monkeypatch):
    calls = []

    def fake_get(self, url, params=None, timeout=None, headers=None):
        calls.append((url, dict(headers or {}), dict(params or {})))
        if url == "https://www.vinted.fr/":
            self.cookies.set("access_token_web", "jeton", domain="www.vinted.fr")
            return _FakeResponse(200, headers={"X-Anon-Id": "abc-123"})
        cookies = {c.name: c.domain for c in self.cookies}
        assert cookies.get("access_token_web")  # le cookie est disponible pour l'hôte api
        return _FakeResponse(200, {"items": [NEW_FORMAT_ITEM, dict(NEW_FORMAT_ITEM, id=7, item_box={
            "accessibility_label": "Trop cher, 90,00 €"})]})

    monkeypatch.setattr("requests.Session.get", fake_get)
    monkeypatch.setattr(VintedClient, "_wait", lambda self: None)
    client = VintedClient()
    found = client.search({"search_text": "levis", "price_to": 25, "brand_ids": [255]}, pages=1)
    url, headers, params = calls[-1]
    assert url == "https://api.vinted.fr/svc-catalogue/items"
    assert headers["X-Anon-Id"] == "abc-123" and headers["Origin"] == "https://www.vinted.fr"
    assert params["attribute_ids[brand]"] == "255"
    assert any(c.domain == "api.vinted.fr" and c.name == "access_token_web" for c in client.session.cookies)
    assert [l.id for l in found] == [10006336415]  # l'annonce à 90 € est écartée par le budget


def test_client_falls_back_to_legacy_search(monkeypatch):
    def fake_get(self, url, params=None, timeout=None, headers=None):
        if "svc-catalogue" in url:
            return _FakeResponse(404)
        if url.endswith("/api/v2/catalog/items"):
            return _FakeResponse(200, {"items": [{"id": 1, "title": "A", "price": "10"}]})
        return _FakeResponse(200)

    monkeypatch.setattr("requests.Session.get", fake_get)
    monkeypatch.setattr(VintedClient, "_wait", lambda self: None)
    client = VintedClient()
    assert [l.id for l in client.search({"search_text": "a"})] == [1]
    assert client.last_search_url.endswith("/api/v2/catalog/items")
