import random
import sqlite3
from datetime import datetime, timedelta, timezone

from vinted_agent.market_study import StudyStore, compute_stats, ranking, run_study
from vinted_agent.models import Listing
from vinted_agent.study_report import write_study_html

T0 = datetime(2026, 11, 1, 8, tzinfo=timezone.utc)


class SimulatedMarket:
    """Marché fictif : chaque niche publie des annonces à un rythme donné, qui se vendent après un délai."""

    def __init__(self, niches: dict, seed: int = 1, timestamps: bool = True, bumps: int = 0):
        rng = random.Random(seed)
        self.timestamps = timestamps
        self.bumps = bumps  # annonces anciennes « remontées » glissées dans les résultats récents
        self.now = T0
        self.items: dict[str, list[tuple[Listing, datetime | None]]] = {}
        next_id = 1
        for name, p in niches.items():
            items = []
            # 3 jours d'annonces existantes avant l'étude + 3 jours pendant
            t = T0 - timedelta(days=3)
            while t < T0 + timedelta(days=3):
                t += timedelta(hours=rng.expovariate(p["per_day"] / 24))
                price = round(rng.uniform(*p["price"]), 2)
                sold_at = t + timedelta(hours=rng.expovariate(1 / p["hours"])) if rng.random() < p["sell_rate"] else None
                items.append((Listing(id=next_id, title=name, price=price, listed_at=t), sold_at))
                next_id += 1
            self.items[name] = items

    def search(self, search: dict, pages: int = 1) -> list[Listing]:
        name = search["search_text"]
        live = [l for l, sold in self.items[name] if l.listed_at <= self.now and (sold is None or sold > self.now)]
        live.sort(key=lambda l: l.listed_at, reverse=True)
        page = live[: pages * 96]
        if self.bumps:
            page = page[: -self.bumps] + live[-self.bumps:]  # les plus anciennes, en fin de page
        if not self.timestamps:
            page = [Listing(id=l.id, title=l.title, price=l.price) for l in page]
        return page

    def truly_sold(self, name: str, start: datetime, end: datetime) -> set[int]:
        return {l.id for l, sold in self.items[name] if sold and start < sold <= end and l.listed_at <= end}


NICHES = {
    # beaucoup de ventes, rapides, prix dispersés : la niche à privilégier
    "rapide": {"per_day": 120, "hours": 10, "sell_rate": 0.7, "price": (8, 60)},
    # ventes lentes, prix serrés
    "lente": {"per_day": 30, "hours": 120, "sell_rate": 0.3, "price": (20, 26)},
    # presque rien ne se vend
    "morte": {"per_day": 20, "hours": 200, "sell_rate": 0.03, "price": (10, 40)},
}


def _run(market, store, hours=72, step=4):
    niches = [{"name": n, "search_text": n} for n in NICHES]
    for h in range(0, hours + 1, step):
        market.now = T0 + timedelta(hours=h)
        run_study(market, store, niches, pages=3, now=market.now)
    return niches


def test_detects_sales_without_false_positives():
    market = SimulatedMarket(NICHES)
    store = StudyStore(sqlite3.connect(":memory:"))
    _run(market, store)
    for name in NICHES:
        detected = {r["listing_id"] for r in store.rows(name) if r["gone_at"]}
        real = market.truly_sold(name, T0, market.now)
        assert detected <= real, f"{name} : annonces déclarées vendues à tort"
        if len(real) > 20:
            assert len(detected) / len(real) > 0.6, f"{name} : trop de ventes manquées"


def test_ranks_fast_niche_first():
    market = SimulatedMarket(NICHES)
    store = StudyStore(sqlite3.connect(":memory:"))
    niches = _run(market, store)
    stats = ranking(store, niches)
    assert stats[0].name == "rapide" and stats[0].verdict == "SE CONCENTRER"
    by_name = {s.name: s for s in stats}
    assert by_name["morte"].score <= by_name["lente"].score < by_name["rapide"].score
    assert by_name["morte"].verdict == "ÉVITER" and by_name["lente"].verdict == "ÉVITER"
    fast = by_name["rapide"]
    assert 40 < fast.sold_per_day < 120
    assert fast.median_hours_to_sell < 24
    assert fast.margin_room > 0.3


def test_single_pass_is_not_enough():
    market = SimulatedMarket(NICHES)
    store = StudyStore(sqlite3.connect(":memory:"))
    run_study(market, store, [{"name": "rapide", "search_text": "rapide"}], pages=3, now=T0)
    s = ranking(store, [{"name": "rapide", "search_text": "rapide"}])[0]
    assert s.verdict == "DONNÉES INSUFFISANTES"


def test_reappearing_listing_is_not_sold():
    store = StudyStore(sqlite3.connect(":memory:"))
    a = Listing(id=1, title="a", price=10, listed_at=T0)
    b = Listing(id=2, title="b", price=10, listed_at=T0 + timedelta(hours=1))
    store.observe("n", [b, a], T0 + timedelta(hours=2))
    store.observe("n", [b], T0 + timedelta(hours=4))  # a disparaît…
    store.observe("n", [b, a], T0 + timedelta(hours=6))  # … puis revient (annonce masquée un temps)
    assert not any(r["gone_at"] for r in store.rows("n"))


def test_report_renders(tmp_path):
    market = SimulatedMarket(NICHES)
    store = StudyStore(sqlite3.connect(":memory:"))
    niches = _run(market, store, hours=24)
    out = write_study_html(ranking(store, niches), tmp_path / "etude.html")
    text = out.read_text(encoding="utf-8")
    assert "Étude de marché Vinted" in text and "rapide" in text
    assert compute_stats(store, "rapide").runs == 7


def test_works_without_publication_time():
    """Les réponses de Vinted ne contiennent pas toujours l'heure de publication."""
    market = SimulatedMarket(NICHES, timestamps=False)
    store = StudyStore(sqlite3.connect(":memory:"))
    niches = _run(market, store)
    detected = {r["listing_id"] for r in store.rows("rapide") if r["gone_at"]}
    real = market.truly_sold("rapide", T0, market.now)
    assert detected <= real and len(detected) / len(real) > 0.6
    stats = ranking(store, niches)
    assert stats[0].name == "rapide" and stats[0].median_hours_to_sell is not None


def test_boosted_old_listings_do_not_create_false_sales():
    market = SimulatedMarket(NICHES, bumps=3)
    store = StudyStore(sqlite3.connect(":memory:"))
    _run(market, store)
    for name in NICHES:
        detected = {r["listing_id"] for r in store.rows(name) if r["gone_at"]}
        assert detected <= market.truly_sold(name, T0, market.now), name
