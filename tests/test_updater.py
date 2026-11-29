import io
import time
import zipfile

import pytest

from vinted_agent.updater import Updater, apply_update, current_version


def make_zip(files: dict[str, str], sha: str = "abc1234def") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(f"Vinted-main/{name}", content)
        z.comment = sha.encode()
    return buf.getvalue()


@pytest.fixture()
def installed(tmp_path):
    base = tmp_path / "Agent Vinted"
    (base / "vinted_agent").mkdir(parents=True)
    (base / "vinted_agent" / "ancien.py").write_text("old")
    (base / "vinted_agent" / "app.py").write_text("v1")
    (base / "requirements.txt").write_text("flask\n")
    (base / "donnees").mkdir()
    (base / "donnees" / "vinted.db").write_text("mes données")
    (base / ".venv").mkdir()
    (base / ".version").write_text("0000000old")
    return base


NEW_FILES = {"vinted_agent/app.py": "v2", "vinted_agent/__init__.py": "", "requirements.txt": "flask\nsegno\n",
             "installer-mac.command": "#!/bin/bash\n", "donnees/piege.txt": "ne doit pas être copié"}


def test_apply_update_replaces_code_and_keeps_data(installed):
    version = apply_update(make_zip(NEW_FILES), installed)
    assert version == "abc1234def"
    assert (installed / "vinted_agent" / "app.py").read_text() == "v2"
    assert not (installed / "vinted_agent" / "ancien.py").exists()
    assert (installed / "donnees" / "vinted.db").read_text() == "mes données"
    assert not (installed / "donnees" / "piege.txt").exists()
    assert (installed / ".venv").is_dir() and not (installed / ".maj-en-cours").exists()


def test_apply_update_rejects_unexpected_archive(installed):
    with pytest.raises(RuntimeError):
        apply_update(make_zip({"autre/chose.txt": "x"}), installed)
    assert (installed / "vinted_agent" / "app.py").read_text() == "v1"


def test_full_update_flow(installed):
    restarted = []
    updater = Updater(base=installed, restart=lambda: restarted.append(True), run_installer=False,
                      fetch_latest=lambda: {"sha": "abc1234def", "title": "Nouveautés", "date": None},
                      fetch_zip=lambda: make_zip(NEW_FILES))
    info = updater.info()
    assert info["available"] and info["current_short"] == "0000000"
    updater.start()
    end = time.time() + 5
    while time.time() < end and not restarted:
        time.sleep(0.05)
    assert restarted and updater.state["status"] == "restarting"
    assert current_version(installed) == "abc1234def"
    assert not updater.info()["available"]


def test_failed_download_keeps_installation(installed):
    def boom():
        raise OSError("pas d'Internet")

    updater = Updater(base=installed, restart=lambda: None, run_installer=False,
                      fetch_latest=lambda: {"sha": "new", "title": "", "date": None}, fetch_zip=boom)
    updater.start()
    end = time.time() + 5
    while time.time() < end and updater.state["status"] != "error":
        time.sleep(0.05)
    assert "pas d'Internet" in updater.state["message"]
    assert (installed / "vinted_agent" / "app.py").read_text() == "v1"


def test_no_network_is_reported_not_raised(installed):
    def offline():
        raise OSError("hors ligne")

    info = Updater(base=installed, fetch_latest=offline).info()
    assert not info["available"] and "hors ligne" in info["error"]


def test_dev_checkout_is_never_replaced(installed):
    (installed / ".git").mkdir()
    updater = Updater(base=installed, fetch_latest=lambda: {"sha": "new", "title": "", "date": None})
    assert not updater.info()["available"]
    assert updater.start()["status"] == "error"


def test_app_exposes_update(tmp_path, installed):
    pytest.importorskip("flask")
    from vinted_agent.app import create_app

    updater = Updater(base=installed, restart=lambda: None, run_installer=False,
                      fetch_latest=lambda: {"sha": "abc1234def", "title": "Nouveautés", "date": None},
                      fetch_zip=lambda: make_zip(NEW_FILES))
    client = create_app(tmp_path / "donnees", source_factory=lambda c: None, updater=updater).test_client()
    info = client.get("/api/update").get_json()
    assert info["available"] and info["latest"]["title"] == "Nouveautés"
    assert client.post("/api/update").get_json()["status"] in ("downloading", "installing", "restarting")
