"""Vérifie, sur le vrai site, que l'agent se connecte et lit correctement les annonces.

À lancer en premier : `python -m vinted_agent diagnostic`. Un échantillon des données brutes est
enregistré dans diagnostic-vinted.json pour corriger rapidement si Vinted a changé son format.
"""

from __future__ import annotations

import json
from pathlib import Path

import requests

from .client import VintedBlocked, VintedClient
from .models import Listing

OK, WARN, FAIL = "OK ", "!! ", "XX "


def run_diagnostic(domain: str, delay: float, query: str, out: Path, emit=None) -> int:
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
    params = client.build_params({"search_text": query, "order": "newest_first"}, page=1)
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
        ("favoris", share(lambda l: l.favourite_count > 0), False),
        ("heure de publication", share(lambda l: l.listed_at is not None), False),
    ]
    for name, ratio, essential in checks:
        if ratio >= 0.8:
            _line(OK, f"{name} : lu sur {ratio:.0%} des annonces")
        else:
            _line(FAIL if essential else WARN, f"{name} : lu sur {ratio:.0%} des annonces")
            problems += 1 if essential else 0

    # 4. Ordre des numéros (base de l'étude de marché)
    promoted = sum(1 for l in listings if l.promoted)
    if promoted:
        _line(OK, f"{promoted} annonce(s) sponsorisée(s) repérée(s) : elles sont exclues de l'étude de marché")
    ids = [l.id for l in listings if not l.promoted]
    decreasing = sum(1 for a, b in zip(ids, ids[1:]) if a > b) / max(1, len(ids) - 1)
    if decreasing >= 0.8:
        _line(OK, f"Tri « plus récentes » cohérent ({decreasing:.0%} des numéros décroissants) : l'étude de marché fonctionnera")
    else:
        _line(FAIL, f"Tri « plus récentes » incohérent ({decreasing:.0%}) : l'étude de marché serait faussée")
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
                               "items": raw_items[:3]}, ensure_ascii=False, indent=1), encoding="utf-8")
    emit("", f"Échantillon des données brutes enregistré dans {out}")
    if problems:
        emit("", "Des problèmes ont été détectés. Envoie ce résultat et le fichier ci-dessus pour adapter l'agent.")
        return 1
    emit("", "Tout est prêt : tu peux lancer l'étude de marché.")
    return 0
