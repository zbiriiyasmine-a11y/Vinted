import time

import pytest

flask = pytest.importorskip("flask")

from vinted_agent.app import create_app  # noqa: E402
from vinted_agent.demo import FixtureSource  # noqa: E402

PHONE = {"REMOTE_ADDR": "192.168.1.20"}


@pytest.fixture()
def app(tmp_path):
    app = create_app(tmp_path, source_factory=lambda config: FixtureSource())
    app.config["TESTING"] = True
    yield app
    jobs = app.config["JOBS"]
    jobs.study.stop()
    jobs.deals.stop()


@pytest.fixture()
def client(app):
    return app.test_client()


def _wait(job, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        if job._thread is None or not job._thread.is_alive():
            return
        time.sleep(0.05)
    raise AssertionError("tâche trop longue")


def test_pages_and_status(client):
    assert b"Agent Vinted" in client.get("/").data
    assert client.get("/static/app.js").status_code == 200
    status = client.get("/api/status").get_json()
    assert status["local"] is True and status["jobs"]["etude"]["running"] is False


def test_default_settings_have_study_niches(client):
    s = client.get("/api/settings").get_json()
    assert len(s["niches"]) == 20 and all(n["etude"] for n in s["niches"])
    assert s["ai_key_set"] in (True, False)


def test_settings_validation_and_save(client):
    s = client.get("/api/settings").get_json()
    niches = s["niches"]
    niches[0].update(affaires=True, price_to="25", resale_price="", min_profit="10,5")
    saved = client.put("/api/settings", json={"niches": niches, "targets": {"min_roi": 0.5}}).get_json()
    first = saved["niches"][0]
    assert first["affaires"] is True and first["price_to"] == 25.0 and first["min_profit"] == 10.5
    assert "resale_price" not in first
    assert saved["targets"]["min_roi"] == 0.5
    bad = client.put("/api/settings", json={"niches": [{"name": "", "search_text": "x"}]})
    assert bad.status_code == 400


def test_phone_access_requires_code(app, client):
    assert client.get("/api/status", environ_base=PHONE).status_code == 403
    token = (app.config["JOBS"].data_dir / "code-acces.txt").read_text().strip()
    resp = client.get(f"/?code={token}", environ_base=PHONE)
    assert resp.status_code == 302
    assert client.get("/api/status", environ_base=PHONE).status_code == 200  # cookie posé
    assert client.get("/api/phone-qr.svg", environ_base=PHONE).status_code == 403  # QR : Mac uniquement


def test_deals_scan_and_purchase_flow(app, client):
    s = client.get("/api/settings").get_json()
    niches = s["niches"]
    niches[0].update(affaires=True, price_to=25, inbound_shipping=4.5)
    client.put("/api/settings", json={"niches": niches, "general": {"check_sellers": False}})

    client.post("/api/jobs/affaires/now")
    _wait(app.config["JOBS"].deals)
    assert app.config["JOBS"].deals.state.last_error is None

    deals = client.get("/api/deals").get_json()
    good = [d for d in deals if d["decision"] in ("ACHETER", "NÉGOCIER")]
    assert good and deals == sorted(deals, key=lambda d: -d["score"])
    nego = next(d for d in deals if d["decision"] == "NÉGOCIER")
    assert nego["message"] and nego["offer_price"]

    pid = client.post(f"/api/deals/{nego['id']}/bought", json={"price": nego["offer_price"]}).get_json()["id"]
    assert all(d["id"] != nego["id"] for d in client.get("/api/deals").get_json())  # retirée de la liste

    client.put(f"/api/purchases/{pid}", json={"status": "vendu", "sale_price": "39"})
    data = client.get("/api/purchases").get_json()
    item = data["items"][0]
    assert item["sale_date"] and item["profit"] == round(39 - item["total_cost"], 2)
    assert data["summary"]["sold"] == 1


def test_manual_purchase_and_delete(client):
    assert client.post("/api/purchases", json={"title": ""}).status_code == 400
    pid = client.post("/api/purchases", json={"title": "Veste", "buy_price": "20"}).get_json()["id"]
    assert client.get("/api/purchases").get_json()["summary"]["in_stock"] == 1
    client.delete(f"/api/purchases/{pid}")
    assert client.get("/api/purchases").get_json()["items"] == []


def test_study_job_runs(app, client):
    client.post("/api/jobs/etude/start")
    jobs = app.config["JOBS"]
    end = time.time() + 10
    while time.time() < end and not jobs.study.state.last_run:
        time.sleep(0.05)
    assert jobs.study.state.running and jobs.study.state.last_error is None
    assert client.get("/api/study").get_json()["runs"] == 1
    client.post("/api/jobs/etude/stop")
    _wait(jobs.study)
    assert not jobs.study.state.running


def test_jobs_resume_after_restart(tmp_path):
    first = create_app(tmp_path, source_factory=lambda c: FixtureSource())
    first.config["JOBS"].study.start()
    first.config["JOBS"].study.stop()
    first.config["JOBS"].deals.start()
    _wait(first.config["JOBS"].study)
    second = create_app(tmp_path, source_factory=lambda c: FixtureSource())
    second.config["JOBS"].resume()
    try:
        assert second.config["JOBS"].deals.state.running and not second.config["JOBS"].study.state.running
    finally:
        first.config["JOBS"].deals.stop()
        second.config["JOBS"].deals.stop()


class _Resp:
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


def _diag(client, timeout=10):
    state = client.post("/api/diagnostic", json={}).get_json()
    end = time.time() + timeout
    while not state["done"] and time.time() < end:
        time.sleep(0.05)
        state = client.get("/api/diagnostic").get_json()
    return state


def test_diagnostic_runs_in_background(client, monkeypatch):
    import json
    from pathlib import Path

    deals = json.loads((Path(__file__).parent / "fixtures" / "deals.json").read_text(encoding="utf-8"))
    deals["items"].sort(key=lambda i: -i["id"])

    def fake_get(self, url, params=None, timeout=None, headers=None):
        if url.endswith("/svc-catalogue/items"):
            return _Resp(200, deals)
        if "/api/v2/users/" in url:
            return _Resp(200, {"user": {"feedback_reputation": 0.9, "feedback_count": 3}})
        return _Resp(200)

    monkeypatch.setattr("requests.Session.get", fake_get)
    monkeypatch.setattr("vinted_agent.client.VintedClient._wait", lambda self: None)
    state = _diag(client)
    assert state["ok"] is True and any("Tout est prêt" in l["text"] for l in state["lines"])


def test_diagnostic_reports_rate_limit_immediately(client, monkeypatch):
    calls = []

    def fake_get(self, url, params=None, timeout=None, headers=None):
        calls.append(url)
        return _Resp(200) if url.endswith("/") else _Resp(429)

    monkeypatch.setattr("requests.Session.get", fake_get)
    monkeypatch.setattr("vinted_agent.client.VintedClient._wait", lambda self: None)
    start = time.time()
    state = _diag(client)
    assert state["done"] and state["ok"] is False and time.time() - start < 5
    assert any("429" in l["text"] for l in state["lines"])


def test_diagnostic_unexpected_error_is_shown(client, monkeypatch):
    def boom(*a, **k):
        raise ValueError("format inattendu")

    monkeypatch.setattr("requests.Session.get", boom)
    monkeypatch.setattr("vinted_agent.client.VintedClient._wait", lambda self: None)
    state = _diag(client)
    assert state["ok"] is False and any("format inattendu" in l["text"] for l in state["lines"])


def test_diagnostic_calibrates_sort_order(client, monkeypatch):
    """Si Vinted ne trie par date qu'avec un autre réglage, le diagnostic le trouve et l'enregistre."""
    import random

    ids = list(range(1000, 1096))

    def fake_get(self, url, params=None, timeout=None, headers=None):
        if url.endswith("/svc-catalogue/items"):
            order = sorted(ids, reverse=True) if (params or {}).get("sort_by") == "newest_first" \
                else random.Random(1).sample(ids, len(ids))
            return _Resp(200, {"items": [{"id": i, "title": f"A{i}", "price": "10", "url": f"/items/{i}"} for i in order]})
        return _Resp(200)

    monkeypatch.setattr("requests.Session.get", fake_get)
    monkeypatch.setattr("vinted_agent.client.VintedClient._wait", lambda self: None)
    state = _diag(client)
    assert state["ok"] is True, state["lines"]
    assert client.get("/api/settings").get_json()["general"]["search_order"] == "sort_by=newest_first"


def test_client_applies_calibrated_order():
    from vinted_agent.client import VintedClient

    p = VintedClient.build_params({"search_text": "x", "order": "newest_first"}, 1, order_style="sort_by=newest_first")
    assert p["sort_by"] == "newest_first" and "order" not in p
    p = VintedClient.build_params({"search_text": "x", "order": "relevance"}, 1, order_style="sort_by=newest_first")
    assert p["order"] == "relevance"
