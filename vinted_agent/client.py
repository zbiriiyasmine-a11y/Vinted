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
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# Recherche : depuis septembre 2026, Vinted la sert sur l'hôte api.vinted.<pays>, chemin /svc-catalogue/items.
# L'ancienne adresse (www…/api/v2/catalog/items) renvoie 404 ; elle reste essayée en secours.
SEARCH_PATH = "/svc-catalogue/items"
LEGACY_SEARCH_PATH = "/api/v2/catalog/items"

LIST_PARAMS = ("catalog_ids", "brand_ids", "size_ids", "status_ids", "color_ids", "material_ids")
SCALAR_PARAMS = ("search_text", "price_from", "price_to", "order", "currency")
# Nouveaux noms des filtres : brand_ids → attribute_ids[brand], etc.
ATTRIBUTE_NAMES = {"catalog_ids": "catalog", "brand_ids": "brand", "size_ids": "size", "status_ids": "status",
                   "color_ids": "color", "material_ids": "material"}


class VintedBlocked(RuntimeError):
    """Vinted refuse l'accès (protection anti-robot ou trop de requêtes)."""


class VintedClient:
    def __init__(self, domain: str = "www.vinted.fr", delay_seconds: float = 3.0, timeout: float = 20.0,
                 patient: bool = True, order_style: str = "order=newest_first"):
        self.domain = domain
        self.base = f"https://{domain}"
        api_host = domain.replace("www.", "api.", 1) if domain.startswith("www.") else f"api.{domain}"
        self.api_host = api_host
        self.api_base = f"https://{api_host}"
        self.delay = delay_seconds
        self.timeout = timeout
        self.patient = patient  # False : on signale tout de suite un refus au lieu d'attendre (diagnostic)
        self.order_style = order_style  # comment demander « plus récentes » (ex. "order=newest_first")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9"})
        self.anon_id: str | None = None
        self._has_cookies = False
        self._last_request = 0.0
        self._seller_cache: dict[int, Seller] = {}
        self._search_url: str | None = None  # adresse de recherche qui a fonctionné
        self.last_search_url: str | None = None

    # --- bas niveau -------------------------------------------------------

    def _wait(self) -> None:
        elapsed = time.monotonic() - self._last_request
        pause = self.delay * random.uniform(0.8, 1.5) - elapsed
        if pause > 0:
            time.sleep(pause)
        self._last_request = time.monotonic()

    def _refresh_cookies(self) -> None:
        """La page d'accueil fournit le cookie de session (access_token_web) et l'identifiant anonyme
        (en-tête X-Anon-Id) que la recherche exige."""
        self._wait()
        resp = self.session.get(
            self.base + "/",
            timeout=self.timeout,
            headers={
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
            },
        )
        if resp.status_code in (403, 429):
            raise VintedBlocked(
                f"Vinted bloque l'accès (HTTP {resp.status_code}). Réessaie plus tard, depuis ta "
                "connexion personnelle, et augmente la pause entre deux requêtes."
            )
        resp.raise_for_status()
        anon = (resp.headers.get("X-Anon-Id") or "").strip()
        if anon:
            self.anon_id = anon
        # Les cookies posés pour www… doivent aussi partir vers api… (hôte de la recherche).
        for cookie in list(self.session.cookies):
            if self.api_host not in (cookie.domain or ""):
                self.session.cookies.set(cookie.name, cookie.value, domain=self.api_host, path="/")
        self._has_cookies = True

    @property
    def has_session_token(self) -> bool:
        return any(c.name == "access_token_web" for c in self.session.cookies)

    def _api_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base,
            "Referer": self.base + "/",
            "Locale": "fr-FR" if self.domain.endswith(".fr") else "en-US",
            "Platform": "web",
            "X-Next-App": "marketplace-web",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "Cache-Control": "no-cache",
        }
        if self.anon_id:
            headers["X-Anon-Id"] = self.anon_id
        return headers

    def _get_url(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not self._has_cookies:
            self._refresh_cookies()
        for attempt in range(4):
            self._wait()
            resp = self.session.get(url, params=params, timeout=self.timeout, headers=self._api_headers())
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
                    "les passages et utilise ta connexion personnelle."
                )
            resp.raise_for_status()
            return resp.json()
        raise VintedBlocked("Vinted refuse les requêtes de façon répétée, passage interrompu.")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Requête vers l'hôte www (profils vendeurs, ancienne API)."""
        return self._get_url(self.base + path, params)

    def search_page(self, params: dict[str, Any]) -> dict[str, Any]:
        """Une page de résultats. Essaie la nouvelle adresse, puis l'ancienne si elle n'existe pas."""
        candidates = [self._search_url] if self._search_url else [
            self.api_base + SEARCH_PATH, self.base + LEGACY_SEARCH_PATH,
        ]
        last_error: Exception | None = None
        for url in candidates:
            try:
                data = self._get_url(url, params)
            except requests.HTTPError as exc:
                if exc.response is not None and exc.response.status_code == 404:
                    last_error = exc
                    continue
                raise
            self._search_url = url
            self.last_search_url = url
            return data
        raise last_error or VintedBlocked("Aucune adresse de recherche Vinted ne répond.")

    # --- haut niveau ------------------------------------------------------

    @staticmethod
    def build_params(search: dict[str, Any], page: int, per_page: int = 96,
                     order_style: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        for key in SCALAR_PARAMS:
            if search.get(key) not in (None, ""):
                params[key] = search[key]
        if order_style is not None and params.get("order") == "newest_first":
            # Vinted a changé le nom de ce réglage par le passé : on utilise celui que le diagnostic a validé.
            del params["order"]
            key, _, value = order_style.partition("=")
            if key:
                params[key] = value
        for key in LIST_PARAMS:
            value = search.get(key)
            if value:
                joined = ",".join(str(v) for v in value) if isinstance(value, (list, tuple)) else str(value)
                params[f"attribute_ids[{ATTRIBUTE_NAMES[key]}]"] = joined  # nom actuel
                params[key] = joined  # ancien nom, ignoré par la nouvelle adresse
        return params

    @staticmethod
    def _within_price(listing: Listing, search: dict[str, Any]) -> bool:
        """Le filtre de prix est appliqué ici aussi : la nouvelle adresse peut l'ignorer."""
        lo, hi = search.get("price_from"), search.get("price_to")
        if lo not in (None, "") and listing.price < float(lo):
            return False
        if hi not in (None, "") and listing.price > float(hi):
            return False
        return True

    def search(self, search: dict[str, Any], pages: int = 1) -> list[Listing]:
        listings: list[Listing] = []
        seen: set[int] = set()
        for page in range(1, pages + 1):
            data = self.search_page(self.build_params(search, page, order_style=self.order_style))
            items = data.get("items") or []
            for raw in items:
                try:
                    item = Listing.from_api(raw, self.domain)
                except (KeyError, ValueError, TypeError) as exc:
                    log.debug("Annonce ignorée (%s) : %s", exc, raw.get("id"))
                    continue
                if item.id not in seen and self._within_price(item, search):
                    seen.add(item.id)
                    listings.append(item)
            if not items:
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
