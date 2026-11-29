"""Analyse optionnelle des meilleurs candidats par Claude (photos + texte).

Activée seulement si `[ai] enabled = true` et qu'une clé ANTHROPIC_API_KEY est disponible.
Seuls les N meilleurs candidats sont envoyés, pour maîtriser le coût.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from .scoring import Opportunity

log = logging.getLogger(__name__)

SYSTEM = (
    "Tu es un expert de l'achat-revente de seconde main sur Vinted. On te montre une annonce "
    "(photos, titre, description, prix) que l'acheteur envisage pour la revendre. Évalue de façon "
    "factuelle et prudente : risque de contrefaçon, état réel visible sur les photos, défauts, et "
    "attrait à la revente. Si les photos ne permettent pas de juger, dis-le plutôt que de deviner. "
    "Réponds en français, de façon concise."
)


class ListingAnalysis(BaseModel):
    authenticity_risk: Literal["faible", "moyen", "élevé"] = Field(
        description="Risque que l'article soit une contrefaçon"
    )
    visible_condition: str = Field(description="État réel visible sur les photos, en une phrase")
    defects: list[str] = Field(description="Défauts visibles ou mentionnés ; liste vide si aucun")
    resale_appeal: int = Field(ge=1, le=10, description="Attrait à la revente, de 1 à 10")
    estimated_resale_price: float | None = Field(
        description="Prix de revente réaliste en euros, ou null si impossible à estimer"
    )
    questions_for_seller: list[str] = Field(description="Questions utiles à poser au vendeur avant d'acheter")
    verdict: str = Field(description="Conclusion en une ou deux phrases")


class ClaudeAnalyzer:
    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", max_photos: int = 4):
        import anthropic  # import différé : la dépendance n'est requise que si l'IA est activée

        self.anthropic = anthropic
        self.client = anthropic.Anthropic()
        self.model = model
        self.effort = effort
        self.max_photos = max_photos

    def analyze(self, opp: Opportunity) -> dict | None:
        lst, ev = opp.listing, opp.evaluation
        content: list[dict] = [
            {"type": "image", "source": {"type": "url", "url": url}}
            for url in (lst.photo_urls or [lst.photo_url])[: self.max_photos]
            if url
        ]
        content.append(
            {
                "type": "text",
                "text": (
                    f"Titre : {lst.title}\nMarque : {lst.brand or 'non précisée'}\nTaille : {lst.size or '-'}\n"
                    f"État déclaré : {lst.condition or '-'}\nPrix : {lst.price:.2f} €\n"
                    f"Description : {lst.description or '(non récupérée)'}\n"
                    f"Prix de revente estimé d'après le marché : "
                    f"{f'{ev.resale_price:.2f} €' if ev.resale_price else 'inconnu'}"
                ),
            }
        )
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM,
                messages=[{"role": "user", "content": content}],
                output_config={"effort": self.effort},
                output_format=ListingAnalysis,
                # Si le modèle décline la requête, l'API la relance sur un modèle de repli.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except self.anthropic.RateLimitError:
            log.warning("Limite de débit Claude atteinte : analyse IA ignorée pour %s", lst.id)
            return None
        except self.anthropic.APIStatusError as exc:
            log.warning("Erreur API Claude (%s) pour %s : %s", exc.status_code, lst.id, exc.message)
            return None
        except self.anthropic.APIConnectionError as exc:
            log.warning("Connexion à Claude impossible : %s", exc)
            return None

        if response.stop_reason == "refusal" or response.parsed_output is None:
            log.info("Pas d'analyse IA pour %s (stop_reason=%s)", lst.id, response.stop_reason)
            return None
        return response.parsed_output.model_dump()
