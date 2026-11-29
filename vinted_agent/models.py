"""Modèle de données d'une annonce Vinted, construit à partir de la réponse JSON du site."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _to_float(value: Any) -> float | None:
    """Vinted renvoie les prix tantôt en chaîne ("12.0"), tantôt en objet {amount, currency_code}."""
    if value is None:
        return None
    if isinstance(value, dict):
        value = value.get("amount")
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


_MONEY = re.compile(r"(\d+(?:[.,]\d{1,2})?)\s?(?:€|\$|£|EUR|zł|Kč)")


def _label_prices(label: str) -> list[float]:
    """Montants lus dans un libellé du type « …, Brand: X, Condition: Y, 5.00 $, 5.95 $ »."""
    return [float(m.replace(",", ".")) for m in _MONEY.findall(label or "")]


def _timestamp(data: dict[str, Any], photo: Any) -> datetime | None:
    """Heure de publication, si la réponse la contient (elle n'est pas garantie)."""
    candidates = []
    if isinstance(photo, dict):
        candidates.append((photo.get("high_resolution") or {}).get("timestamp"))
    candidates += [data.get("created_at_ts"), data.get("created_at"), data.get("last_push_up_at")]
    for value in candidates:
        if value in (None, ""):
            continue
        try:
            if isinstance(value, (int, float)) or str(value).isdigit():
                return datetime.fromtimestamp(int(value), tz=timezone.utc)
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except (ValueError, OSError, OverflowError):
            continue
    return None


@dataclass
class Seller:
    id: int | None
    login: str = ""
    feedback_reputation: float | None = None  # 0..1 (1 = 5 étoiles)
    feedback_count: int | None = None


@dataclass
class Listing:
    id: int
    title: str
    price: float
    currency: str = "EUR"
    brand: str = ""
    size: str = ""
    condition: str = ""
    url: str = ""
    photo_url: str = ""
    photo_urls: list[str] = field(default_factory=list)
    description: str = ""
    favourite_count: int = 0
    view_count: int = 0
    listed_at: datetime | None = None
    seller: Seller = field(default_factory=lambda: Seller(id=None))
    promoted: bool = False  # annonce sponsorisée (« boost ») glissée dans les résultats

    @classmethod
    def from_api(cls, data: dict[str, Any], domain: str = "www.vinted.fr") -> "Listing":
        """Lit une annonce en acceptant les différentes formes connues des réponses de Vinted
        (les noms de champs ont varié selon les versions du site)."""
        box = data.get("item_box") if isinstance(data.get("item_box"), dict) else {}
        label = box.get("accessibility_label") or ""
        raw_price = data.get("price")
        price = _to_float(raw_price)
        if price is None:
            amounts = _label_prices(label)
            # Le premier montant du libellé est le prix, le second inclut les frais acheteur.
            price = amounts[0] if amounts else (_to_float(data.get("total_item_price")) or 0.0)
        currency = "EUR"
        if isinstance(raw_price, dict):
            currency = raw_price.get("currency_code") or currency
        else:
            currency = data.get("currency") or currency

        photo = data.get("photo") or {}
        photos = data.get("photos") or ([photo] if photo else [])
        photo_urls = []
        for p in photos:
            if not isinstance(p, dict):
                continue
            url = p.get("url") or p.get("full_size_url")
            if not url:
                thumbs = [t for t in (p.get("thumbnails") or []) if isinstance(t, dict) and t.get("url")]
                url = max(thumbs, key=lambda t: t.get("width") or 0)["url"] if thumbs else None
            if url:
                photo_urls.append(url)

        listed_at = _timestamp(data, photo)

        user = data.get("user") or {}
        seller = Seller(
            id=user.get("id"),
            login=user.get("login") or "",
            feedback_reputation=_to_float(user.get("feedback_reputation")),
            feedback_count=user.get("feedback_count"),
        )

        label_parts = {}
        for part in label.split(", "):
            key, sep, value = part.partition(": ")
            if sep:
                label_parts[key.strip().lower()] = value.strip()

        brand = data.get("brand_title") or label_parts.get("brand") or label_parts.get("marque") or ""
        if not brand and isinstance(data.get("brand"), dict):
            brand = data["brand"].get("title") or ""
        elif not brand and isinstance(data.get("brand"), str):
            brand = data["brand"]

        size = data.get("size_title") or label_parts.get("size") or label_parts.get("taille") or ""
        if not size and isinstance(data.get("size"), dict):
            size = data["size"].get("title") or ""

        condition = (data.get("status") or data.get("condition") or label_parts.get("condition")
                     or label_parts.get("état") or "")
        if isinstance(condition, dict):
            condition = condition.get("title") or ""

        url = data.get("url") or ""
        if url.startswith("/"):
            url = f"https://{domain}{url}"
        if not url and data.get("id"):
            url = f"https://{domain}/items/{data['id']}"

        title = data.get("title") or ""
        if not title and label:
            title = label.split(", ")[0]

        return cls(
            id=int(data["id"]),
            title=title,
            price=price,
            currency=currency,
            brand=brand,
            size=size,
            condition=str(condition),
            url=url,
            photo_url=photo_urls[0] if photo_urls else "",
            photo_urls=photo_urls,
            description=data.get("description") or "",
            favourite_count=int(data.get("favourite_count") or data.get("favorites_count") or 0),
            view_count=int(data.get("view_count") or 0),
            listed_at=listed_at,
            seller=seller,
            promoted="promoted" in str(data.get("content_source") or "") or bool(data.get("promoted")),
        )

    def age_hours(self, now: datetime | None = None) -> float | None:
        if not self.listed_at:
            return None
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - self.listed_at).total_seconds() / 3600)
