"""Application avec interface : serveur local (Mac) accessible depuis le navigateur et le téléphone.

Lancement : `python -m vinted_agent.app` (l'app « Agent Vinted » installée sur le Mac le fait pour toi).
L'interface est servie sur http://localhost:8765. Depuis un téléphone connecté au même Wi-Fi, on y
accède avec l'adresse et le QR code affichés dans l'app ; un code secret protège cet accès.
"""

from __future__ import annotations

import argparse
import dataclasses
import logging
import os
import secrets
import socket
import threading
import webbrowser
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, redirect, request, send_from_directory

from .config import Config, config_from_dict, load_config, save_config
from .jobs import JobManager
from .market_study import DEFAULT_NICHES, StudyStore, ranking
from .storage import Store

log = logging.getLogger("vinted_agent.app")

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
DEFAULT_PORT = 8765
LOCAL_ADDRESSES = {"127.0.0.1", "::1", "localhost"}

NUMERIC_NICHE_KEYS = {
    "price_from", "price_to", "min_profit", "min_roi", "inbound_shipping", "resale_price",
    "resale_price_factor", "pages",
}


def default_config() -> Config:
    config = config_from_dict({})
    config.niches = [dict(n, etude=True, affaires=False) for n in DEFAULT_NICHES]
    return config


def clean_niche(raw: dict[str, Any]) -> dict[str, Any]:
    """Nettoie une niche venue de l'interface : champs vides retirés, nombres convertis."""
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if value in (None, "", []):
            continue
        if key in NUMERIC_NICHE_KEYS:
            value = float(str(value).replace(",", "."))
            if key == "pages":
                value = int(value)
        elif key in ("brand_ids", "size_ids", "catalog_ids", "status_ids", "color_ids", "material_ids"):
            if isinstance(value, str):
                value = [int(v) for v in value.replace(";", ",").split(",") if v.strip()]
        elif key in ("etude", "affaires"):
            value = bool(value)
        else:
            value = str(value).strip()
        out[key] = value
    out.setdefault("etude", False)
    out.setdefault("affaires", False)
    if not out.get("name") or not out.get("search_text"):
        raise ValueError("Chaque niche doit avoir un nom et des mots-clés de recherche.")
    return out


def _short_version() -> str | None:
    from .updater import current_version

    v = current_version()
    return v[:7] if v else None


def lan_ip() -> str | None:
    """Adresse du Mac sur le réseau local (aucune donnée n'est envoyée)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            return None if ip.startswith("127.") else ip
    except OSError:
        return None


def create_app(data_dir: Path, source_factory=None, port: int = DEFAULT_PORT, updater=None) -> Flask:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    config_path = data_dir / "reglages.json"
    token_path = data_dir / "code-acces.txt"
    if not config_path.exists():
        save_config(default_config(), config_path)
    if not token_path.exists():
        token_path.write_text(secrets.token_urlsafe(9), encoding="utf-8")
    token = token_path.read_text(encoding="utf-8").strip()

    # Clé API Anthropic (analyse des photos) : fichier lisible par le seul utilisateur du Mac.
    key_path = data_dir / "cle-anthropic.txt"
    if key_path.exists() and not os.environ.get("ANTHROPIC_API_KEY"):
        os.environ["ANTHROPIC_API_KEY"] = key_path.read_text(encoding="utf-8").strip()

    config_lock = threading.Lock()

    def get_config() -> Config:
        with config_lock:
            return load_config(config_path)

    if source_factory is None:
        from .client import VintedClient

        def source_factory(config: Config):
            return VintedClient(config.general.domain, config.general.request_delay_seconds,
                                order_style=config.general.search_order)

    jobs = JobManager(data_dir, get_config, source_factory)
    if updater is None:
        from .updater import Updater

        updater = Updater()
    app = Flask(__name__, static_folder=None)
    app.config["JOBS"] = jobs
    app.config["UPDATER"] = updater
    app.json.ensure_ascii = False

    def store() -> Store:
        return Store(jobs.db_path)

    def is_local() -> bool:
        return (request.remote_addr or "") in LOCAL_ADDRESSES

    @app.errorhandler(Exception)
    def on_error(exc):
        from werkzeug.exceptions import HTTPException

        if isinstance(exc, HTTPException):
            return exc
        log.exception("Erreur dans %s", request.path)
        return jsonify({"error": f"Erreur interne : {type(exc).__name__} : {exc}"}), 500

    @app.before_request
    def check_access():
        if is_local():
            return None
        code = request.args.get("code")
        if code and secrets.compare_digest(code, token):
            resp = redirect(request.path)
            resp.set_cookie("acces", token, max_age=3600 * 24 * 365, httponly=True, samesite="Strict")
            return resp
        if secrets.compare_digest(request.cookies.get("acces", ""), token):
            return None
        return Response(
            "<h1>Accès protégé</h1><p>Scanne le QR code affiché dans l'app Agent Vinted sur ton Mac.</p>",
            status=403, mimetype="text/html",
        )

    # --- pages ---------------------------------------------------------------

    @app.get("/")
    def index():
        return send_from_directory(WEB, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(WEB, name)

    # --- état général --------------------------------------------------------

    @app.get("/api/status")
    def status():
        s = store()
        try:
            deals = s.list_deals()
            summary = s.purchase_summary()
        finally:
            s.close()
        out = {
            "jobs": jobs.status(),
            "deals_count": sum(1 for d in deals if d["decision"] in ("ACHETER", "NÉGOCIER")),
            "purchases": summary,
            "local": is_local(),
            "version": _short_version(),
        }
        if is_local():
            ip = lan_ip()
            out["phone_url"] = f"http://{ip}:{port}/?code={token}" if ip else None
        return jsonify(out)

    @app.get("/api/phone-qr.svg")
    def phone_qr():
        if not is_local():
            abort(403)
        import segno

        ip = lan_ip()
        if not ip:
            abort(404)
        import io

        qr = segno.make(f"http://{ip}:{port}/?code={token}", error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="svg", scale=5, border=2, dark="#1d1d1b", light="#ffffff", xmldecl=False)
        return Response(buf.getvalue(), mimetype="image/svg+xml")

    # --- mises à jour --------------------------------------------------------

    @app.get("/api/update")
    def update_info():
        return jsonify(updater.info(force=request.args.get("force") == "1"))

    @app.get("/api/update/state")
    def update_state():
        return jsonify(updater.state)

    @app.post("/api/update")
    def update_start():
        return jsonify(updater.start())

    # --- tâches --------------------------------------------------------------

    @app.post("/api/jobs/<name>/<action>")
    def job_action(name, action):
        job = {"etude": jobs.study, "affaires": jobs.deals}.get(name)
        if not job or action not in ("start", "stop", "now"):
            abort(404)
        if action == "start":
            job.start()
        elif action == "stop":
            job.stop()
        else:
            job.run_now()
        return jsonify(jobs.status())

    diag = {"running": False, "done": False, "ok": None, "lines": [], "file": str(data_dir / "diagnostic-vinted.json")}
    diag_lock = threading.Lock()

    def _run_diagnostic(query: str) -> None:
        from .diagnostic import run_diagnostic

        def emit(status: str, text: str) -> None:
            diag["lines"].append({"status": status, "text": text})
            log.info("Diagnostic : %s %s", status, text)

        try:
            config = get_config()
            def save_order(style: str) -> None:
                with config_lock:
                    current = load_config(config_path)
                    current.general.search_order = style
                    save_config(current, config_path)

            code = run_diagnostic(config.general.domain, config.general.request_delay_seconds, query,
                                  data_dir / "diagnostic-vinted.json", emit=emit, on_order=save_order)
            diag["ok"] = code == 0
        except Exception as exc:  # toute erreur doit s'afficher dans l'interface
            log.exception("Diagnostic interrompu")
            emit("XX", f"Erreur inattendue : {type(exc).__name__} : {exc}")
            diag["ok"] = False
        finally:
            diag["running"] = False
            diag["done"] = True

    @app.post("/api/diagnostic")
    def diagnostic_start():
        with diag_lock:
            if not diag["running"]:
                diag.update(running=True, done=False, ok=None, lines=[])
                query = (request.get_json(silent=True) or {}).get("query") or "levis 501"
                threading.Thread(target=_run_diagnostic, args=(query,), daemon=True).start()
        return jsonify(diag)

    @app.get("/api/diagnostic")
    def diagnostic_state():
        return jsonify(diag)

    # --- étude de marché -----------------------------------------------------

    @app.get("/api/study")
    def study():
        config = get_config()
        s = store()
        try:
            stats = ranking(StudyStore(s.conn), config.study_niches())
        finally:
            s.close()
        rows = [dataclasses.asdict(x) for x in stats]
        return jsonify({
            "niches": rows,
            "observed_days": max((x["observed_days"] for x in rows), default=0),
            "runs": max((x["runs"] for x in rows), default=0),
        })

    # --- bonnes affaires -----------------------------------------------------

    @app.get("/api/deals")
    def deals():
        s = store()
        try:
            return jsonify(s.list_deals(include_dismissed=request.args.get("tout") == "1"))
        finally:
            s.close()

    @app.post("/api/deals/<int:listing_id>/dismiss")
    def dismiss(listing_id):
        s = store()
        try:
            s.dismiss_deal(listing_id, (request.get_json(silent=True) or {}).get("dismissed", True))
        finally:
            s.close()
        return jsonify({"ok": True})

    @app.post("/api/deals/<int:listing_id>/bought")
    def bought(listing_id):
        body = request.get_json(silent=True) or {}
        s = store()
        try:
            deal = s.get_deal(listing_id)
            if not deal:
                abort(404)
            price = float(body.get("price") or deal["offer_price"] or deal["price"])
            config = get_config()
            costs = config.costs
            niche = next((n for n in config.deal_searches() if n.get("name") == deal["niche"]), {})
            shipping = float(niche.get("inbound_shipping", costs.inbound_shipping))
            fees = costs.buyer_protection_fixed + costs.buyer_protection_rate * price + shipping + costs.packaging_cost
            pid = s.add_purchase({
                "listing_id": listing_id, "title": deal["title"], "niche": deal["niche"], "url": deal["url"],
                "photo_url": deal["photo_url"], "buy_price": price, "buy_costs": round(fees, 2),
                "target_price": deal.get("resale_price"),
            })
            s.dismiss_deal(listing_id)
        finally:
            s.close()
        return jsonify({"id": pid})

    # --- achats --------------------------------------------------------------

    @app.get("/api/purchases")
    def purchases():
        s = store()
        try:
            return jsonify({"items": s.list_purchases(), "summary": s.purchase_summary()})
        finally:
            s.close()

    def _purchase_payload() -> dict:
        body = request.get_json(silent=True) or {}
        for key in ("buy_price", "buy_costs", "target_price", "sale_price", "sale_costs"):
            if key in body:
                v = body[key]
                body[key] = None if v in (None, "") else float(str(v).replace(",", "."))
        return body

    @app.post("/api/purchases")
    def add_purchase():
        body = _purchase_payload()
        if not body.get("title") or body.get("buy_price") is None:
            return jsonify({"error": "Indique au moins un titre et un prix d'achat."}), 400
        s = store()
        try:
            return jsonify({"id": s.add_purchase(body)})
        finally:
            s.close()

    @app.put("/api/purchases/<int:pid>")
    def update_purchase(pid):
        s = store()
        try:
            s.update_purchase(pid, _purchase_payload())
        finally:
            s.close()
        return jsonify({"ok": True})

    @app.delete("/api/purchases/<int:pid>")
    def delete_purchase(pid):
        s = store()
        try:
            s.delete_purchase(pid)
        finally:
            s.close()
        return jsonify({"ok": True})

    # --- réglages ------------------------------------------------------------

    def settings_payload(config: Config) -> dict:
        out = config.to_dict()
        out["ai_key_set"] = bool(os.environ.get("ANTHROPIC_API_KEY"))
        return out

    @app.get("/api/settings")
    def get_settings():
        return jsonify(settings_payload(get_config()))

    @app.put("/api/settings")
    def put_settings():
        body = request.get_json(silent=True) or {}
        key = (body.pop("ai_key", "") or "").strip()
        if key:
            key_path.write_text(key, encoding="utf-8")
            os.chmod(key_path, 0o600)
            os.environ["ANTHROPIC_API_KEY"] = key
        try:
            current = get_config().to_dict()
            for section in ("general", "costs", "targets", "ai", "study"):
                if section in body:
                    current[section].update(body[section])
            if "niches" in body:
                current["niches"] = [clean_niche(n) for n in body["niches"]]
            current["general"]["db_path"] = str(jobs.db_path)
            config = config_from_dict(current)
        except (ValueError, TypeError) as exc:
            return jsonify({"error": str(exc)}), 400
        with config_lock:
            save_config(config, config_path)
        return jsonify(settings_payload(config))

    @app.post("/api/quit")
    def quit_app():
        # Les tâches actives sont mémorisées et reprendront au prochain lancement de l'app.
        threading.Timer(0.5, app.config.get("SHUTDOWN", lambda: None)).start()
        return jsonify({"ok": True})

    return app


def main(argv: list[str] | None = None) -> int:
    from werkzeug.serving import make_server

    parser = argparse.ArgumentParser(prog="vinted_agent.app", description="Agent Vinted : application avec interface")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data", default=str(ROOT / "donnees"), help="dossier des données")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    app = create_app(Path(args.data), port=args.port)
    try:
        server = make_server("0.0.0.0", args.port, app, threaded=True)
    except OSError as exc:
        log.error("Impossible d'utiliser le port %s (%s). Un autre programme l'utilise peut-être : "
                  "redémarre le Mac ou ferme l'autre programme.", args.port, exc)
        return 1
    app.config["SHUTDOWN"] = server.shutdown
    app.config["JOBS"].resume()

    url = f"http://localhost:{args.port}"
    log.info("Agent Vinted démarré : %s", url)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    log.info("Agent Vinted arrêté")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
