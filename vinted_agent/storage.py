"""Historique local (SQLite) : annonces déjà vues, prix observés et décisions prises."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Listing

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    listing_id   INTEGER NOT NULL,
    search_name  TEXT    NOT NULL,
    kind         TEXT    NOT NULL,          -- 'market' (comparables) ou 'deal' (annonce candidate)
    title        TEXT,
    price        REAL    NOT NULL,
    condition    TEXT,
    seen_at      TEXT    NOT NULL,
    PRIMARY KEY (listing_id, search_name, kind)
);
CREATE TABLE IF NOT EXISTS decisions (
    listing_id   INTEGER PRIMARY KEY,
    search_name  TEXT NOT NULL,
    decision     TEXT NOT NULL,
    score        INTEGER,
    price        REAL,
    offer_price  REAL,
    url          TEXT,
    decided_at   TEXT NOT NULL,
    notified     INTEGER NOT NULL DEFAULT 0
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path = "vinted.db"):
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(SCHEMA)

    def record(self, search_name: str, kind: str, listings: list[Listing]) -> None:
        now = _now()
        self.conn.executemany(
            """INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(listing_id, search_name, kind)
               DO UPDATE SET price = excluded.price, seen_at = excluded.seen_at""",
            [(l.id, search_name, kind, l.title, l.price, l.condition, now) for l in listings],
        )
        self.conn.commit()

    def market_prices(self, search_name: str, days: int = 30) -> list[float]:
        """Prix des annonces comparables (recherche sans filtre de prix, pour ne pas biaiser la médiane)."""
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        rows = self.conn.execute(
            "SELECT price FROM observations WHERE search_name = ? AND kind = 'market' AND seen_at >= ?",
            (search_name, since),
        ).fetchall()
        return [r[0] for r in rows]

    def last_market_scan(self, search_name: str) -> datetime | None:
        row = self.conn.execute(
            "SELECT MAX(seen_at) FROM observations WHERE search_name = ? AND kind = 'market'",
            (search_name,),
        ).fetchone()
        return datetime.fromisoformat(row[0]) if row and row[0] else None

    def save_decision(self, listing: Listing, search_name: str, decision: str, score: int, offer: float | None) -> bool:
        """Enregistre la décision. Renvoie True si l'annonce est nouvelle (jamais évaluée)."""
        exists = self.conn.execute("SELECT 1 FROM decisions WHERE listing_id = ?", (listing.id,)).fetchone()
        self.conn.execute(
            """INSERT INTO decisions (listing_id, search_name, decision, score, price, offer_price, url, decided_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(listing_id) DO UPDATE SET decision = excluded.decision, score = excluded.score,
                   price = excluded.price, offer_price = excluded.offer_price, decided_at = excluded.decided_at""",
            (listing.id, search_name, decision, score, listing.price, offer, listing.url, _now()),
        )
        self.conn.commit()
        return exists is None

    def close(self) -> None:
        self.conn.close()
