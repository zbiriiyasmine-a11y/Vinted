"""Messages prêts à copier pour négocier, et regroupement des achats par vendeur (lots)."""

from __future__ import annotations

import math
from collections import defaultdict

from .pricing import eur
from .scoring import Opportunity


def offer_message(opp: Opportunity) -> str:
    ev = opp.evaluation
    if ev.decision == "NÉGOCIER" and ev.offer_price:
        return (
            f"Bonjour, votre article « {opp.listing.title} » m'intéresse. "
            f"Seriez-vous d'accord pour {eur(ev.offer_price)} ? Je peux payer tout de suite. Merci !"
        )
    if ev.decision == "ACHETER":
        return "Prix déjà rentable : achat direct conseillé (une petite offre reste possible si l'annonce est ancienne)."
    return ""


def bundles(opportunities: list[Opportunity], discount_hint: float = 0.10) -> list[dict]:
    """Repère les vendeurs qui ont plusieurs articles intéressants : un lot économise une livraison
    et permet de demander une remise globale."""
    by_seller: dict[int, list[Opportunity]] = defaultdict(list)
    for opp in opportunities:
        if opp.decision in ("ACHETER", "NÉGOCIER") and opp.listing.seller.id:
            by_seller[opp.listing.seller.id].append(opp)

    result = []
    for seller_id, opps in by_seller.items():
        if len(opps) < 2:
            continue
        total = sum(o.listing.price for o in opps)
        target = math.floor(sum((o.evaluation.offer_price or o.listing.price) for o in opps) * (1 - discount_hint))
        titles = ", ".join(f"« {o.listing.title} »" for o in opps)
        result.append(
            {
                "seller": opps[0].listing.seller.login or str(seller_id),
                "count": len(opps),
                "total_price": round(total, 2),
                "target_price": target,
                "items": opps,
                "message": (
                    f"Bonjour, je suis intéressé(e) par plusieurs de vos articles : {titles}. "
                    f"Accepteriez-vous {target} € pour le lot ? Je peux payer tout de suite. Merci !"
                ),
            }
        )
    return sorted(result, key=lambda b: -b["count"])
