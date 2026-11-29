"""Score global d'une opportunité (0-100) et signaux d'alerte."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .models import Listing
from .pricing import Evaluation

# Mots qui signalent un défaut ou une contrefaçon (comparés sans accents ni majuscules).
DEFECT_WORDS = [
    "tache", "trou", "dechir", "abim", "defaut", "a reparer", "pour pieces", "ne fonctionne",
    "hors service", "fissur", "rayure", "bouloche", "decolore", "manque", "casse", "use ",
]
FAKE_WORDS = ["replica", "replique", "copie", "inspired", "inspire", "style ", "type ", "imitation", "fake"]


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return " " + re.sub(r"\s+", " ", text.lower()) + " "


def red_flags(listing: Listing) -> list[str]:
    text = _normalize(f"{listing.title} {listing.description}")
    flags = []
    defects = [w.strip() for w in DEFECT_WORDS if w in text]
    if defects:
        flags.append("Défaut mentionné : " + ", ".join(defects))
    fakes = [w.strip() for w in FAKE_WORDS if w in text]
    if fakes:
        flags.append("Authenticité douteuse : " + ", ".join(fakes))
    rep, count = listing.seller.feedback_reputation, listing.seller.feedback_count
    if count is not None and count == 0:
        flags.append("Vendeur sans aucune évaluation")
    elif rep is not None and rep < 0.85:
        flags.append(f"Vendeur mal noté ({rep * 5:.1f}/5)")
    return flags


@dataclass
class Opportunity:
    listing: Listing
    search_name: str
    evaluation: Evaluation
    flags: list[str] = field(default_factory=list)
    score: int = 0
    ai: dict | None = None
    message: str = ""

    @property
    def decision(self) -> str:
        return self.evaluation.decision


def apply_flags(opp: Opportunity) -> None:
    """Une annonce rentable mais suspecte (contrefaçon, défaut) passe en « À VÉRIFIER » :
    on demande des photos ou des précisions au vendeur avant d'acheter."""
    ev = opp.evaluation
    if ev.decision not in ("ACHETER", "NÉGOCIER"):
        return
    serious = [f for f in opp.flags if f.startswith(("Authenticité", "Défaut"))]
    if opp.ai and opp.ai.get("authenticity_risk") == "élevé":
        serious.append("Contrefaçon probable selon l'analyse IA")
    if serious:
        ev.decision = "À VÉRIFIER"
        ev.reason = f"{ev.reason}, mais : {'; '.join(serious)}"


def compute_score(opp: Opportunity) -> int:
    ev, lst = opp.evaluation, opp.listing
    if ev.roi is None or ev.profit is None:
        return 0

    score = 0.0
    score += min(ev.roi, 1.5) / 1.5 * 45  # rentabilité : jusqu'à 45 pts
    score += min(max(ev.profit, 0), 40) / 40 * 25  # bénéfice en € : jusqu'à 25 pts

    age = lst.age_hours()
    if age is not None:  # annonce récente = moins de concurrence d'acheteurs
        score += 10 if age < 2 else 6 if age < 24 else 2 if age < 72 else 0

    score += min(lst.favourite_count, 20) / 20 * 10  # demande : jusqu'à 10 pts

    rep, count = lst.seller.feedback_reputation, lst.seller.feedback_count or 0
    if rep is not None:
        score += rep * 5 + min(count, 50) / 50 * 5  # fiabilité vendeur : jusqu'à 10 pts

    score -= 20 * len(opp.flags)

    if opp.ai:
        risk = opp.ai.get("authenticity_risk")
        score -= {"élevé": 40, "moyen": 15}.get(risk, 0)
        appeal = opp.ai.get("resale_appeal")
        if isinstance(appeal, (int, float)):
            score += (appeal - 5) * 2

    if ev.decision == "NÉGOCIER" and ev.offer_profit is not None:
        score -= 5  # rien n'est garanti tant que le vendeur n'a pas accepté
    if ev.decision == "IGNORER":
        score = min(score, 30)
    return int(max(0, min(100, round(score))))
