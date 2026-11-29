"""Alertes sur le téléphone via ntfy (https://ntfy.sh) : gratuit, sans compte, appli iOS/Android."""

from __future__ import annotations

import logging

import requests

from .pricing import eur
from .scoring import Opportunity

log = logging.getLogger(__name__)


def notify(url: str, opp: Opportunity) -> None:
    ev, lst = opp.evaluation, opp.listing
    action = f"offre {eur(ev.offer_price)}" if ev.offer_price else "achat direct"
    gain = ev.offer_profit if ev.offer_price else ev.profit
    body = (
        f"{lst.title} — {eur(lst.price)} → revente ~{eur(ev.resale_price)}, "
        f"bénéfice {eur(gain)}. Conseil : {action}."
    )
    try:
        requests.post(
            url,
            data=body.encode("utf-8"),
            headers={
                "Title": f"{opp.decision} · score {opp.score}".encode("utf-8"),
                "Click": lst.url,
                "Tags": "moneybag",
            },
            timeout=10,
        )
    except requests.RequestException as exc:
        log.warning("Notification non envoyée : %s", exc)
