"""Calculs d'achat-revente : prix du marché, coûts réels, marge, prix d'achat maximum et offre à proposer.

Toute la logique est déterministe et testable : c'est le cœur de l'optimisation des achats.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

# Coefficients d'ajustement du prix de revente selon l'état déclaré sur Vinted.
CONDITION_FACTORS = {
    "neuf avec étiquette": 1.15,
    "neuf sans étiquette": 1.05,
    "très bon état": 1.0,
    "bon état": 0.9,
    "satisfaisant": 0.7,
}


def eur(value: float) -> str:
    """Montant au format français : 17,50 €."""
    return f"{value:.2f} €".replace(".", ",")


@dataclass
class CostSettings:
    buyer_protection_fixed: float = 0.70  # frais « Protection acheteurs » : part fixe
    buyer_protection_rate: float = 0.05  # … et part proportionnelle au prix
    inbound_shipping: float = 3.50  # livraison payée à l'achat
    packaging_cost: float = 0.50  # emballage pour la revente
    resale_extra_costs: float = 0.0  # boosts, nettoyage, retouches…


@dataclass
class Targets:
    min_profit: float = 8.0  # bénéfice net minimum par article (€)
    min_roi: float = 0.40  # rentabilité minimum (bénéfice / coût total)
    resale_price_factor: float = 0.85  # les annonces en ligne surestiment le prix réel de vente
    min_offer_ratio: float = 0.70  # en dessous, une offre a peu de chances d'être acceptée


@dataclass
class MarketStats:
    sample_size: int
    median: float
    p25: float
    p75: float

    @property
    def reliable(self) -> bool:
        return self.sample_size >= 8


def market_stats(prices: list[float]) -> MarketStats | None:
    """Prix médian et quartiles des annonces comparables, valeurs aberrantes (IQR) retirées."""
    values = sorted(p for p in prices if p and p > 0)
    if len(values) < 3:
        return None
    q1, _, q3 = statistics.quantiles(values, n=4, method="inclusive")
    iqr = q3 - q1
    low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    trimmed = [v for v in values if low <= v <= high] or values
    if len(trimmed) >= 3:
        q1, _, q3 = statistics.quantiles(trimmed, n=4, method="inclusive")
    return MarketStats(
        sample_size=len(trimmed),
        median=round(statistics.median(trimmed), 2),
        p25=round(q1, 2),
        p75=round(q3, 2),
    )


def condition_factor(condition: str) -> float:
    return CONDITION_FACTORS.get((condition or "").strip().lower(), 1.0)


def expected_resale_price(
    stats: MarketStats | None,
    condition: str,
    targets: Targets,
    override: float | None = None,
) -> float | None:
    """Prix auquel on peut raisonnablement revendre.

    Si l'utilisateur connaît son marché (prix de vente constatés), `override` est prioritaire.
    """
    if override:
        return round(override * condition_factor(condition), 2)
    if not stats:
        return None
    return round(stats.median * targets.resale_price_factor * condition_factor(condition), 2)


def total_cost(price: float, costs: CostSettings) -> float:
    """Coût réel d'un achat : prix + protection acheteurs + livraison + emballage + frais de revente."""
    protection = costs.buyer_protection_fixed + costs.buyer_protection_rate * price
    return round(
        price + protection + costs.inbound_shipping + costs.packaging_cost + costs.resale_extra_costs, 2
    )


def max_buy_price(resale: float, costs: CostSettings, targets: Targets) -> float:
    """Prix d'achat le plus élevé qui respecte à la fois le bénéfice minimum et la rentabilité minimum.

    coût(p) = (1 + taux) · p + k  avec k = frais fixes.
    On veut : revente − coût ≥ bénéfice_min  et  revente ≥ (1 + ROI_min) · coût.
    """
    fixed = (
        costs.buyer_protection_fixed + costs.inbound_shipping + costs.packaging_cost + costs.resale_extra_costs
    )
    cost_cap = min(resale - targets.min_profit, resale / (1 + targets.min_roi))
    p = (cost_cap - fixed) / (1 + costs.buyer_protection_rate)
    return max(0.0, math.floor(p * 2) / 2)  # arrondi au 0,50 € inférieur


@dataclass
class Evaluation:
    resale_price: float | None
    total_cost: float
    profit: float | None
    roi: float | None
    max_price: float | None
    decision: str  # ACHETER | NÉGOCIER | IGNORER | À VÉRIFIER
    offer_price: float | None
    reason: str
    offer_profit: float | None = None  # bénéfice si l'offre est acceptée


def evaluate(
    price: float,
    resale: float | None,
    costs: CostSettings,
    targets: Targets,
) -> Evaluation:
    cost = total_cost(price, costs)
    if resale is None:
        return Evaluation(None, cost, None, None, None, "À VÉRIFIER", None, "Pas assez d'annonces comparables")

    profit = round(resale - cost, 2)
    roi = round(profit / cost, 3) if cost else None
    ceiling = max_buy_price(resale, costs, targets)

    if price <= ceiling:
        return Evaluation(resale, cost, profit, roi, ceiling, "ACHETER", None, "Rentable au prix affiché")

    if ceiling > 0 and ceiling >= price * targets.min_offer_ratio:
        offer = ceiling
        return Evaluation(
            resale,
            cost,
            profit,
            roi,
            ceiling,
            "NÉGOCIER",
            offer,
            f"Rentable à {eur(offer)} au lieu de {eur(price)}",
            offer_profit=round(resale - total_cost(offer, costs), 2),
        )

    return Evaluation(resale, cost, profit, roi, ceiling, "IGNORER", None, "Marge insuffisante même après négociation")
