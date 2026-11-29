"""Vérifie, sur le vrai site, que l'agent se connecte et lit correctement les annonces.

À lancer en premier : `python -m vinted_agent diagnostic`. Un échantillon des données brutes est
enregistré dans diagnostic-vinted.json pour corriger rapidement si Vinted a changé son format.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import requests

from .client import VintedBlocked, VintedClient
from .models import Listing

OK, WARN, FAIL = "OK ", "!! ", "XX "

# Façons possibles de demander « les plus récentes d'abord » (Vinted a déjà renommé ses réglages).
ORDER_VARIANTS = [
    "order=newest_first", "sort_by=newest_first", "sort=newest_first", "order=newest", "sort_by=newest", "",
]


def _decreasing_share(listings: list[Listing]) -> float:
    ids = [l.id for l in listings if not l.promoted]
    return sum(1 for a, b in zip(ids, ids[1:]) if a > b) / max(1, len(ids) - 1)


def run_diagnostic(domain: str, delay: float, query: str, out: Path, emit=None, on_order=None) -> int:
    """Renvoie 0 si tout va bien. `emit(statut, texte)` reçoit chaque ligne (affichage par défaut)."""
    if emit is None:
        def emit(status: str, text: str) -> None:
            print(f"  [{status.strip()}] {text}" if status else text)

    def _line(status: str, text: str) -> None:
        emit(status.strip() or "OK", text)

    emit("", f"Diagnostic de la connexion à {domain}")
    client = VintedClient(domain, delay_seconds=min(delay, 2.0), timeout=15, patient=False)
    problems = 0

    # 1. Connexion
    try:
        client._refresh_cookies()
        _line(OK, "Page d'accueil chargée, cookie de session obtenu")
    except VintedBlocked as exc:
        _line(FAIL, str(exc))
        return 1
    except requests.RequestException as exc:
        _line(FAIL, f"Connexion impossible : {exc}")
        return 1

    _line(OK if client.has_session_token else WARN,
          "Cookie de session Vinted reçu" if client.has_session_token else "Cookie de session Vinted absent")
    _line(OK if client.anon_id else WARN,
          "Identifiant anonyme reçu" if client.anon_id else "Identifiant anonyme (X-Anon-Id) absent")

    # 2. Recherche
    params = client.build_params({"search_text": query, "order": "newest_first"}, page=1,
                                 order_style=ORDER_VARIANTS[0])
    try:
        data = client.search_page(params)
    except VintedBlocked as exc:
        _line(FAIL, f"Recherche refusée : {exc}")
        return 1
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        body = ""
        if getattr(exc, "response", None) is not None:
            body = (exc.response.text or "")[:2000]
        out.write_text(json.dumps({"params": params, "error": str(exc), "status": status, "body": body},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        _line(FAIL, f"Recherche refusée : {exc}")
        return 1
    raw_items = data.get("items") or []
    if not raw_items:
        _line(FAIL, f"La recherche « {query} » ne renvoie aucune annonce (clés reçues : {list(data)[:10]})")
        out.write_text(json.dumps(data, ensure_ascii=False, indent=1)[:20000], encoding="utf-8")
        return 1
    _line(OK, f"Recherche « {query} » : {len(raw_items)} annonces reçues ({client.last_search_url})")

    # 3. Lecture des champs
    listings: list[Listing] = []
    for raw in raw_items:
        try:
            listings.append(Listing.from_api(raw, domain))
        except (KeyError, ValueError, TypeError):
            pass
    n = len(listings)
    if n < len(raw_items):
        _line(WARN, f"{len(raw_items) - n} annonces illisibles sur {len(raw_items)}")
        problems += 1

    def share(pred) -> float:
        return sum(1 for l in listings if pred(l)) / n if n else 0

    checks = [
        ("prix", share(lambda l: l.price > 0), True),
        ("lien de l'annonce", share(lambda l: bool(l.url)), True),
        ("marque", share(lambda l: bool(l.brand)), False),
        ("taille", share(lambda l: bool(l.size)), False),
        ("état", share(lambda l: bool(l.condition)), False),
        ("photo", share(lambda l: bool(l.photo_url)), False),
        ("vendeur", share(lambda l: bool(l.seller.id)), False),
        ("favoris", sum(1 for r in raw_items if "favourite_count" in r or "favorites_count" in r) / len(raw_items), False),
        ("heure de publication", share(lambda l: l.listed_at is not None), False),
    ]
    for name, ratio, essential in checks:
        if ratio >= 0.8:
            _line(OK, f"{name} : lu sur {ratio:.0%} des annonces")
        else:
            _line(FAIL if essential else WARN, f"{name} : lu sur {ratio:.0%} des annonces")
            problems += 1 if essential else 0

    # 4. Tri « plus récentes » (base de l'étude de marché) : on essaie plusieurs réglages
    sources = Counter(str(r.get("content_source")) for r in raw_items)
    promoted = sum(1 for l in listings if l.promoted)
    if promoted:
        _line(OK, f"{promoted} annonce(s) sponsorisée(s) repérée(s) : elles sont exclues de l'étude de marché")
    results = {ORDER_VARIANTS[0]: (_decreasing_share(listings), [l.id for l in listings])}
    for style in ORDER_VARIANTS[1:]:
        if results[max(results, key=lambda k: results[k][0])][0] >= 0.95:
            break  # un réglage fonctionne déjà parfaitement
        try:
            variant = client.build_params({"search_text": query, "order": "newest_first"}, page=1, order_style=style)
            page = [Listing.from_api(r, domain) for r in (client.search_page(variant).get("items") or [])]
        except (VintedBlocked, requests.RequestException, KeyError, ValueError, TypeError) as exc:
            emit("", f"Tri « {style or 'aucun'} » : non testé ({exc})")
            continue
        results[style] = (_decreasing_share(page), [l.id for l in page])
    for style, (ratio, _) in results.items():
        emit("", f"Tri « {style or 'aucun'} » : {ratio:.0%} des annonces dans l'ordre de publication")
    best = max(results, key=lambda k: results[k][0])
    if results[best][0] >= 0.9:
        _line(OK, f"Tri « plus récentes » validé avec le réglage « {best} » : l'étude de marché fonctionnera")
        if on_order:
            on_order(best)
    else:
        _line(FAIL, f"Aucun réglage ne trie par date de publication (meilleur : {results[best][0]:.0%}) : "
                    "l'étude de marché serait faussée")
        problems += 1

    # 5. Fiche vendeur
    seller = next((l for l in listings if l.seller.id), None)
    if seller:
        client.enrich_sellers([seller])
        if seller.seller.feedback_reputation is not None:
            _line(OK, f"Note des vendeurs lisible (ex. {seller.seller.feedback_reputation * 5:.1f}/5)")
        else:
            _line(WARN, "Note des vendeurs indisponible : l'agent fonctionnera sans ce critère")

    out.write_text(json.dumps({"url": client.last_search_url, "params": params,
                               "top_level_keys": list(data), "pagination": data.get("pagination"),
                               "item_keys": sorted({k for r in raw_items for k in r}),
                               "content_sources": dict(sources),
                               "order_tests": {k or "aucun": {"ratio": round(v[0], 3), "ids": v[1]} for k, v in results.items()},
                               "items": raw_items[:3]}, ensure_ascii=False, indent=1), encoding="utf-8")
    emit("", f"Échantillon des données brutes enregistré dans {out}")
    if problems:
        emit("", "Des problèmes ont été détectés. Envoie ce résultat et le fichier ci-dessus pour adapter l'agent.")
        return 1
    emit("", "Tout est prêt : tu peux lancer l'étude de marché.")
    return 0
