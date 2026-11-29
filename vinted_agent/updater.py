"""Mises à jour automatiques depuis GitHub : vérification, téléchargement, installation, redémarrage.

Le dépôt est public : aucune connexion à GitHub n'est nécessaire. Seul le code est remplacé ;
le dossier `donnees` (réglages, historique, achats) et l'environnement Python sont conservés.
"""

from __future__ import annotations

import io
import logging
import re
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import requests

log = logging.getLogger(__name__)

REPO = "zbiriiyasmine-a11y/Vinted"
BRANCH = "main"
COMMIT_URL = f"https://api.github.com/repos/{REPO}/commits/{BRANCH}"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/{BRANCH}"
# Ce que la mise à jour remplace (tout le reste, dont `donnees` et `.venv`, est conservé).
MANAGED = ("vinted_agent", "assets", "requirements.txt", "README.md", "installer-mac.command",
           "config.example.toml", "lancer-windows.bat")
CHECK_EVERY = 3600  # secondes


def install_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def current_version(base: Path | None = None) -> str | None:
    try:
        return (base or install_dir()).joinpath(".version").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def is_dev_checkout(base: Path | None = None) -> bool:
    """Copie de développement (dépôt git) : on ne la remplace jamais automatiquement."""
    return (base or install_dir()).joinpath(".git").exists()


def latest_commit(timeout: float = 10) -> dict:
    resp = requests.get(COMMIT_URL, timeout=timeout, headers={"Accept": "application/vnd.github+json"})
    resp.raise_for_status()
    data = resp.json()
    message = (data.get("commit") or {}).get("message") or ""
    title = message.splitlines()[0] if message else ""
    title = re.sub(r"^\w+(\([^)]*\))?!?:\s*", "", title)  # « feat(mac): … » → « … »
    return {
        "sha": data["sha"],
        "title": title[:1].upper() + title[1:],
        "date": ((data.get("commit") or {}).get("committer") or {}).get("date"),
    }


def apply_update(zip_bytes: bytes, base: Path) -> str | None:
    """Remplace le code de `base` par celui de l'archive. Renvoie la version (commit) de l'archive."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        version = archive.comment.decode("ascii", "ignore").strip() or None  # GitHub y met le commit
        with tempfile.TemporaryDirectory() as tmp:
            archive.extractall(tmp)
            roots = [p for p in Path(tmp).iterdir() if p.is_dir()]
            if len(roots) != 1 or not (roots[0] / "vinted_agent").is_dir():
                raise RuntimeError("Archive de mise à jour inattendue")
            root = roots[0]
            staging = base / ".maj-en-cours"
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir()
            for name in MANAGED:
                src = root / name
                if src.is_dir():
                    shutil.copytree(src, staging / name)
                elif src.exists():
                    shutil.copy2(src, staging / name)
            # Remplacement élément par élément, le plus court possible.
            for name in MANAGED:
                new = staging / name
                if not new.exists():
                    continue
                old = base / name
                if old.is_dir():
                    shutil.rmtree(old)
                elif old.exists():
                    old.unlink()
                new.rename(old)
            shutil.rmtree(staging, ignore_errors=True)
    installer = base / "installer-mac.command"
    if installer.exists():
        installer.chmod(0o755)
    return version


class Updater:
    def __init__(self, base: Path | None = None, restart=None, run_installer: bool = True,
                 fetch_latest=latest_commit, fetch_zip=None):
        self.base = base or install_dir()
        self.restart = restart or self._restart_process
        self.run_installer = run_installer
        self.fetch_latest = fetch_latest
        self.fetch_zip = fetch_zip or self._download_zip
        self.state = {"status": "idle", "message": "", "latest": None, "checked_at": None}
        self._lock = threading.Lock()

    # --- vérification --------------------------------------------------------

    def info(self, force: bool = False) -> dict:
        now = time.time()
        if force or not self.state["checked_at"] or now - self.state["checked_at"] > CHECK_EVERY:
            try:
                self.state["latest"] = self.fetch_latest()
                self.state["error"] = None
            except Exception as exc:  # pas d'Internet, GitHub indisponible…
                self.state["error"] = f"Vérification impossible : {exc}"
            self.state["checked_at"] = now
        current = current_version(self.base)
        latest = self.state["latest"]
        return {
            **self.state,
            "current": current,
            "current_short": current[:7] if current else None,
            "dev": is_dev_checkout(self.base),
            "available": bool(latest and latest["sha"] != current and not is_dev_checkout(self.base)),
        }

    # --- installation --------------------------------------------------------

    def start(self) -> dict:
        with self._lock:
            if self.state["status"] in ("downloading", "installing", "restarting"):
                return self.state
            if is_dev_checkout(self.base):
                self.state.update(status="error", message="Copie de développement : mise à jour automatique désactivée.")
                return self.state
            self.state.update(status="downloading", message="Téléchargement de la nouvelle version…")
            threading.Thread(target=self._run, daemon=True).start()
            return self.state

    def _download_zip(self) -> bytes:
        resp = requests.get(ZIP_URL, timeout=60)
        resp.raise_for_status()
        return resp.content

    def _run(self) -> None:
        try:
            data = self.fetch_zip()
            self.state.update(status="installing", message="Installation…")
            old_requirements = (self.base / "requirements.txt").read_text(encoding="utf-8") \
                if (self.base / "requirements.txt").exists() else ""
            version = apply_update(data, self.base) or (self.state.get("latest") or {}).get("sha")
            if self.run_installer:
                self._post_install(old_requirements)
            if version:
                (self.base / ".version").write_text(version, encoding="utf-8")
            self.state.update(status="restarting", message="Redémarrage de l'agent…")
            log.info("Mise à jour installée (%s), redémarrage", version)
            threading.Timer(1.0, self.restart).start()
        except Exception as exc:
            log.exception("Mise à jour impossible")
            self.state.update(status="error", message=f"Mise à jour impossible : {exc}")

    def _post_install(self, old_requirements: str) -> None:
        """Nouvelles dépendances et app Mac régénérée (l'installateur sait faire les deux)."""
        installer = self.base / "installer-mac.command"
        if sys.platform == "darwin" and installer.exists():
            subprocess.run(["/bin/bash", str(installer), "--mise-a-jour"], cwd=self.base, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, timeout=900)
            return
        new_requirements = (self.base / "requirements.txt").read_text(encoding="utf-8")
        if new_requirements != old_requirements:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(self.base / "requirements.txt")],
                           check=True, timeout=900)

    @staticmethod
    def _restart_process() -> None:
        """Relance le programme à l'identique, avec le nouveau code (même processus pour macOS)."""
        logging.shutdown()
        os.execv(sys.executable, [sys.executable, "-m", "vinted_agent.app", "--no-browser", *sys.argv[1:]])
