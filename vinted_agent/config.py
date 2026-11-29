"""Configuration : fichier TOML (ligne de commande) ou JSON (application, modifiable depuis l'interface)."""

from __future__ import annotations

import json
import tomllib
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .pricing import CostSettings, Targets


@dataclass
class AISettings:
    enabled: bool = False
    model: str = "claude-opus-5-5"
    effort: str = "medium"
    max_items_per_scan: int = 10


@dataclass
class GeneralSettings:
    domain: str = "www.vinted.fr"
    request_delay_seconds: float = 3.0
    db_path: str = "vinted.db"
    report_dir: str = "rapports"
    market_refresh_hours: float = 12.0
    market_pages: int = 2
    check_sellers: bool = True
    notify_url: str = ""  # ex. https://ntfy.sh/mon-sujet-secret pour recevoir les alertes sur le téléphone
    notify_min_score: int = 60
    deals_interval_minutes: float = 20  # surveillance des bonnes affaires depuis l'application
    search_order: str = "order=newest_first"  # réglage de tri « plus récentes », calibré par le diagnostic


@dataclass
class StudySettings:
    pages: int = 2  # pages « plus récentes » relevées par niche et par passage (96 annonces par page)
    interval_minutes: float = 120  # écart entre deux passages en mode --watch


@dataclass
class Config:
    general: GeneralSettings
    costs: CostSettings
    targets: Targets
    ai: AISettings
    searches: list[dict[str, Any]] = field(default_factory=list)
    study: StudySettings = field(default_factory=StudySettings)
    niches: list[dict[str, Any]] = field(default_factory=list)  # vide = niches par défaut

    def deal_searches(self) -> list[dict[str, Any]]:
        """Recherches de bonnes affaires : sections [[searches]] + niches marquées « affaires »."""
        return list(self.searches) + [n for n in self.niches if n.get("affaires")]

    def study_niches(self) -> list[dict[str, Any]]:
        """Niches de l'étude de marché : celles marquées « etude », sinon la liste par défaut."""
        from .market_study import DEFAULT_NICHES

        if not self.niches:
            return [dict(n) for n in DEFAULT_NICHES]
        return [n for n in self.niches if n.get("etude", True)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "general": asdict(self.general),
            "costs": asdict(self.costs),
            "targets": asdict(self.targets),
            "ai": asdict(self.ai),
            "study": asdict(self.study),
            "searches": self.searches,
            "niches": self.niches,
        }


def _build(cls, data: dict[str, Any] | None):
    allowed = {f.name for f in fields(cls)}
    unknown = set(data or {}) - allowed
    if unknown:
        raise ValueError(f"Clés inconnues dans [{cls.__name__}] : {', '.join(sorted(unknown))}")
    return cls(**(data or {}))


def config_from_dict(raw: dict[str, Any]) -> Config:
    searches = raw.get("searches") or []
    niches = raw.get("niches") or []
    for kind, entries in (("searches", searches), ("niches", niches)):
        for s in entries:
            if not s.get("name") or not s.get("search_text"):
                raise ValueError(f"Chaque [[{kind}]] doit avoir un « name » et un « search_text ».")
    return Config(
        general=_build(GeneralSettings, raw.get("general")),
        costs=_build(CostSettings, raw.get("costs")),
        targets=_build(Targets, raw.get("targets")),
        ai=_build(AISettings, raw.get("ai")),
        searches=searches,
        study=_build(StudySettings, raw.get("study")),
        niches=niches,
    )


def load_config(path: str | Path) -> Config:
    path = Path(path)
    if path.suffix == ".json":
        return config_from_dict(json.loads(path.read_text(encoding="utf-8")))
    with open(path, "rb") as fh:
        return config_from_dict(tomllib.load(fh))


def save_config(config: Config, path: str | Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(config.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
