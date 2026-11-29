"""Historique local (SQLite) : annonces déjà vues, prix observés et décisions prises."""

from __future__ import annotations

import json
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
CREATE TABLE IF NOT EXISTS deals (
    listing_id   INTEGER PRIMARY KEY,
    niche        TEXT NOT NULL,
    decision     TEXT NOT NULL,
    score        INTEGER NOT NULL,
    data         TEXT NOT NULL,             -- fiche complète (JSON) affichée dans l'interface
    first_seen   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    dismissed    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS purchases (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    listing_id   INTEGER,
    title        TEXT NOT NULL,
    niche        TEXT,
    url          TEXT,
    photo_url    TEXT,
    buy_price    REAL NOT NULL,
    buy_costs    REAL NOT NULL DEFAULT 0,   -- protection acheteurs, livraison, emballage…
    buy_date     TEXT NOT NULL,
    target_price REAL,                      -- prix de revente visé
    sale_price   REAL,
    sale_costs   REAL NOT NULL DEFAULT 0,
    sale_date    TEXT,
    status       TEXT NOT NULL DEFAULT 'en stock',  -- en stock | en vente | vendu
    notes        TEXT NOT NULL DEFAULT ''
);
"""

PURCHASE_FIELDS = (
    "listing_id", "title", "niche", "url", "photo_url", "buy_price", "buy_costs", "buy_date",
    "target_price", "sale_price", "sale_costs", "sale_date", "status", "notes",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: str | Path = "vinted.db"):
        self.conn = sqlite3.connect(str(path), timeout=30)
        if str(path) != ":memory:":
            self.conn.execute("PRAGMA journal_mode=WAL")  # lectures de l'interface pendant la collecte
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

    # --- bonnes affaires affichées dans l'interface --------------------------

    def save_deal(self, listing_id: int, niche: str, decision: str, score: int, data: dict) -> None:
        now = _now()
        self.conn.execute(
            """INSERT INTO deals (listing_id, niche, decision, score, data, first_seen, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(listing_id) DO UPDATE SET decision = excluded.decision, score = excluded.score,
                   data = excluded.data, updated_at = excluded.updated_at""",
            (listing_id, niche, decision, score, json.dumps(data, ensure_ascii=False), now, now),
        )
        self.conn.commit()

    def list_deals(self, include_dismissed: bool = False, max_age_days: int = 7) -> list[dict]:
        since = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        rows = self.conn.execute(
            f"""SELECT data, first_seen, updated_at, dismissed FROM deals WHERE updated_at >= ?
                {'' if include_dismissed else 'AND dismissed = 0'} ORDER BY score DESC""",
            (since,),
        ).fetchall()
        out = []
        for data, first_seen, updated_at, dismissed in rows:
            item = json.loads(data)
            item.update(first_seen=first_seen, updated_at=updated_at, dismissed=bool(dismissed))
            out.append(item)
        return out

    def get_deal(self, listing_id: int) -> dict | None:
        row = self.conn.execute("SELECT data FROM deals WHERE listing_id = ?", (listing_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def dismiss_deal(self, listing_id: int, dismissed: bool = True) -> None:
        self.conn.execute("UPDATE deals SET dismissed = ? WHERE listing_id = ?", (int(dismissed), listing_id))
        self.conn.commit()

    # --- suivi des achats ----------------------------------------------------

    def add_purchase(self, data: dict) -> int:
        values = {k: data.get(k) for k in PURCHASE_FIELDS if data.get(k) is not None}
        values.setdefault("buy_date", datetime.now().date().isoformat())
        cols = ", ".join(values)
        cur = self.conn.execute(
            f"INSERT INTO purchases ({cols}) VALUES ({', '.join('?' * len(values))})", tuple(values.values())
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def update_purchase(self, purchase_id: int, data: dict) -> None:
        values = {k: data[k] for k in PURCHASE_FIELDS if k in data}
        if values.get("status") == "vendu" and not values.get("sale_date"):
            values["sale_date"] = datetime.now().date().isoformat()
        if not values:
            return
        sets = ", ".join(f"{k} = ?" for k in values)
        self.conn.execute(f"UPDATE purchases SET {sets} WHERE id = ?", (*values.values(), purchase_id))
        self.conn.commit()

    def delete_purchase(self, purchase_id: int) -> None:
        self.conn.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,))
        self.conn.commit()

    def list_purchases(self) -> list[dict]:
        self.conn.row_factory = sqlite3.Row
        try:
            rows = self.conn.execute("SELECT * FROM purchases ORDER BY buy_date DESC, id DESC").fetchall()
        finally:
            self.conn.row_factory = None
        out = []
        for r in rows:
            item = dict(r)
            cost = (item["buy_price"] or 0) + (item["buy_costs"] or 0)
            item["total_cost"] = round(cost, 2)
            if item["sale_price"] is not None and item["status"] == "vendu":
                item["profit"] = round(item["sale_price"] - (item["sale_costs"] or 0) - cost, 2)
            else:
                item["profit"] = None
            out.append(item)
        return out

    def purchase_summary(self) -> dict:
        items = self.list_purchases()
        sold = [p for p in items if p["profit"] is not None]
        stock = [p for p in items if p["status"] != "vendu"]
        invested = sum(p["total_cost"] for p in items)
        profit = sum(p["profit"] for p in sold)
        days = []
        for p in sold:
            try:
                days.append((datetime.fromisoformat(p["sale_date"]) - datetime.fromisoformat(p["buy_date"])).days)
            except (TypeError, ValueError):
                pass
        return {
            "count": len(items),
            "sold": len(sold),
            "in_stock": len(stock),
            "invested": round(invested, 2),
            "stock_value": round(sum(p["total_cost"] for p in stock), 2),
            "revenue": round(sum(p["sale_price"] for p in sold), 2),
            "profit": round(profit, 2),
            "roi": round(profit / sum(p["total_cost"] for p in sold), 3) if sold else None,
            "avg_days_to_sell": round(sum(days) / len(days), 1) if days else None,
        }

    def close(self) -> None:
        self.conn.close()
