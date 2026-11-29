"""Lecture du fichier de configuration TOML."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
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


@dataclass
class Config:
    general: GeneralSettings
    costs: CostSettings
    targets: Targets
    ai: AISettings
    searches: list[dict[str, Any]] = field(default_factory=list)


def _build(cls, data: dict[str, Any] | None):
    allowed = {f.name for f in fields(cls)}
    unknown = set(data or {}) - allowed
    if unknown:
        raise ValueError(f"Clés inconnues dans [{cls.__name__}] : {', '.join(sorted(unknown))}")
    return cls(**(data or {}))


def load_config(path: str | Path) -> Config:
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    searches = raw.get("searches") or []
    if not searches:
        raise ValueError("Le fichier de configuration doit contenir au moins une section [[searches]].")
    for s in searches:
        if not s.get("name") or not s.get("search_text"):
            raise ValueError("Chaque [[searches]] doit avoir un « name » et un « search_text ».")
    return Config(
        general=_build(GeneralSettings, raw.get("general")),
        costs=_build(CostSettings, raw.get("costs")),
        targets=_build(Targets, raw.get("targets")),
        ai=_build(AISettings, raw.get("ai")),
        searches=searches,
    )
