"""Accès en lecture aux annonces Vinted, via les mêmes requêtes que le site web.

Vinted n'a pas d'API publique : ce client imite un navigateur, garde les cookies de session
et espace ses requêtes. Usage personnel et volume faible uniquement.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any, Iterable

import requests

from .models import Listing, Seller

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

# Paramètres de recherche acceptés par /api/v2/catalog/items (les listes sont jointes par des virgules).
LIST_PARAMS = ("catalog_ids", "brand_ids", "size_ids", "status_ids", "color_ids", "material_ids")
SCALAR_PARAMS = ("search_text", "price_from", "price_to", "order", "currency")


class VintedBlocked(RuntimeError):
    """Vinted refuse l'accès (protection anti-robot ou trop de requêtes)."""


class VintedClient:
    def __init__(self, domain: str = "www.vinted.fr", delay_seconds: float = 3.0, timeout: float = 20.0,
                 patient: bool = True):
        self.domain = domain
        self.base = f"https://{domain}"
        self.delay = delay_seconds
        self.timeout = timeout
        self.patient = patient  # False : on signale tout de suite un refus au lieu d'attendre (diagnostic)
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "fr-FR,fr;q=0.9",
                "Referer": self.base + "/",
            }
        )
        self._has_cookies = False
        self._last_request = 0.0
        self._seller_cache: dict[int, Seller] = {}

    # --- bas niveau -------------------------------------------------------

    def _wait(self) -> None:
        elapsed = time.monotonic() - self._last_request
        pause = self.delay * random.uniform(0.8, 1.5) - elapsed
        if pause > 0:
            time.sleep(pause)
        self._last_request = time.monotonic()

    def _refresh_cookies(self) -> None:
        """La page d'accueil dépose le cookie de session nécessaire à l'API."""
        self._wait()
        resp = self.session.get(self.base + "/", timeout=self.timeout, headers={"Accept": "text/html"})
        if resp.status_code in (403, 429):
            raise VintedBlocked(
                f"Vinted bloque l'accès (HTTP {resp.status_code}). Réessaie plus tard, depuis ta "
                "connexion personnelle, et augmente request_delay_seconds."
            )
        resp.raise_for_status()
        self._has_cookies = True

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._has_cookies:
            self._refresh_cookies()
        for attempt in range(4):
            self._wait()
            resp = self.session.get(self.base + path, params=params, timeout=self.timeout)
            if resp.status_code == 401 and attempt == 0:
                log.info("Session expirée, renouvellement des cookies")
                self._refresh_cookies()
                continue
            if resp.status_code == 429:
                if not self.patient:
                    raise VintedBlocked(
                        "Vinted demande de ralentir (HTTP 429, trop de requêtes). Attends une heure avant de réessayer."
                    )
                backoff = 30 * (attempt + 1)
                log.warning("Trop de requêtes, pause de %ss", backoff)
                time.sleep(backoff)
                continue
            if resp.status_code == 403:
                raise VintedBlocked(
                    "Vinted a bloqué la requête (HTTP 403, protection anti-robot). Espace davantage "
                    "les scans et lance l'agent depuis ta connexion personnelle."
                )
            resp.raise_for_status()
            return resp.json()
        raise VintedBlocked("Vinted refuse les requêtes de façon répétée, scan interrompu.")

    # --- haut niveau ------------------------------------------------------

    @staticmethod
    def build_params(search: dict[str, Any], page: int, per_page: int = 96) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        for key in SCALAR_PARAMS:
            if search.get(key) not in (None, ""):
                params[key] = search[key]
        for key in LIST_PARAMS:
            value = search.get(key)
            if value:
                params[key] = ",".join(str(v) for v in value) if isinstance(value, (list, tuple)) else value
        return params

    def search(self, search: dict[str, Any], pages: int = 1) -> list[Listing]:
        listings: list[Listing] = []
        seen: set[int] = set()
        for page in range(1, pages + 1):
            data = self._get("/api/v2/catalog/items", self.build_params(search, page))
            items = data.get("items") or []
            for raw in items:
                try:
                    item = Listing.from_api(raw, self.domain)
                except (KeyError, ValueError, TypeError) as exc:
                    log.debug("Annonce ignorée (%s) : %s", exc, raw.get("id"))
                    continue
                if item.id not in seen:
                    seen.add(item.id)
                    listings.append(item)
            if len(items) < 96:
                break
        return listings

    def enrich_sellers(self, listings: Iterable[Listing]) -> None:
        """Récupère la note et le nombre d'évaluations des vendeurs (une requête par vendeur, mise en cache)."""
        for listing in listings:
            sid = listing.seller.id
            if not sid:
                continue
            if sid not in self._seller_cache:
                try:
                    user = self._get(f"/api/v2/users/{sid}").get("user") or {}
                except (requests.RequestException, VintedBlocked) as exc:
                    log.warning("Vendeur %s non récupéré : %s", sid, exc)
                    continue
                self._seller_cache[sid] = Seller(
                    id=sid,
                    login=user.get("login") or listing.seller.login,
                    feedback_reputation=user.get("feedback_reputation"),
                    feedback_count=user.get("feedback_count"),
                )
            listing.seller = self._seller_cache[sid]
