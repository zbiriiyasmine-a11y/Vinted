"""Modèle de données d'une annonce Vinted, construit à partir de la réponse JSON du site."""

from __future__ import annotations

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

    @classmethod
    def from_api(cls, data: dict[str, Any], domain: str = "www.vinted.fr") -> "Listing":
        price = _to_float(data.get("price")) or 0.0
        currency = "EUR"
        if isinstance(data.get("price"), dict):
            currency = data["price"].get("currency_code") or currency
        else:
            currency = data.get("currency") or currency

        photo = data.get("photo") or {}
        photos = data.get("photos") or ([photo] if photo else [])
        photo_urls = [p.get("url") for p in photos if isinstance(p, dict) and p.get("url")]

        listed_at = None
        ts = (photo.get("high_resolution") or {}).get("timestamp") if isinstance(photo, dict) else None
        if ts:
            listed_at = datetime.fromtimestamp(int(ts), tz=timezone.utc)

        user = data.get("user") or {}
        seller = Seller(
            id=user.get("id"),
            login=user.get("login") or "",
            feedback_reputation=_to_float(user.get("feedback_reputation")),
            feedback_count=user.get("feedback_count"),
        )

        url = data.get("url") or ""
        if url.startswith("/"):
            url = f"https://{domain}{url}"
        if not url and data.get("id"):
            url = f"https://{domain}/items/{data['id']}"

        return cls(
            id=int(data["id"]),
            title=data.get("title") or "",
            price=price,
            currency=currency,
            brand=data.get("brand_title") or "",
            size=data.get("size_title") or "",
            condition=data.get("status") or "",
            url=url,
            photo_url=photo_urls[0] if photo_urls else "",
            photo_urls=photo_urls,
            description=data.get("description") or "",
            favourite_count=int(data.get("favourite_count") or 0),
            view_count=int(data.get("view_count") or 0),
            listed_at=listed_at,
            seller=seller,
        )

    def age_hours(self, now: datetime | None = None) -> float | None:
        if not self.listed_at:
            return None
        now = now or datetime.now(timezone.utc)
        return max(0.0, (now - self.listed_at).total_seconds() / 3600)
