"""Schémas Pydantic pour encadrer les réponses de l'IA Stratège et valider les requêtes.

Ces classes servent de « contrat » strict : si Gemini oublie un champ, invente
une structure bizarre ou dépasse la longueur SMS, Pydantic refuse la réponse
automatiquement avant qu'elle n'arrive dans la base ou à l'écran.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class MatchRecommendation(BaseModel):
    """Un match réel issu de The Odds API mis en avant dans le cahier des charges."""

    match_label: str = Field(..., description="Ex: Arsenal vs Chelsea")
    competition: str = Field(..., description="Compétition issue du flux sportif légal")
    kickoff_time_utc: str = Field(..., description="Date/heure UTC exacte du match")
    suggested_odds_angle: str = Field(..., description="Cotes 1-X-2 observées et angle de réactivation")
    campaign_hook: str = Field(..., description="Accroche marketing factuelle liée au match")


class SmsCampaignDraft(BaseModel):
    """Brouillon de SMS prêt à être relu, ajusté et copié par le marketeur."""

    sms_text: str = Field(
        ...,
        min_length=10,
        max_length=480,
        description=(
            "SMS marketing court et adaptable incluant explicitement la note "
            "[Ajouter promo/offre dispo sur la plateforme si nécessaire], le match phare et le lien du site."
        ),
    )
    promo_placeholder_note: str = Field(
        default="[Ajouter promo/offre dispo sur la plateforme si nécessaire]",
        description="Note explicite indiquant au marketeur où insérer une promotion active.",
    )
    target_url: str = Field(..., description="URL officielle de la marque (ex: [LIEN DE VOTRE PLATEFORME])")
    featured_match: str = Field(..., description="Match phare mis en avant dans le SMS")


class CampaignKPIs(BaseModel):
    """Comment l'équipe marketing mesurera si la campagne a réussi."""

    primary_metric: str = Field(..., description="Indicateur principal de succès (ex: taux de réactivation 14j)")
    target_horizon_days: int = Field(..., ge=1, le=90, description="Horizon d'évaluation en jours")
    success_criteria: list[str] = Field(..., min_length=1, description="Critères mesurables de succès")


class PosterCreativeCopy(BaseModel):
    """Texte publicitaire B2C dédié uniquement à l'affiche client (sans jargon CRM interne)."""

    headline: str = Field(
        default="",
        max_length=90,
        description="Accroche client courte (4 à 8 mots) orientée émotion/enjeu, style grand bookmaker.",
    )
    subline: str = Field(
        default="",
        max_length=160,
        description="Sous-titre positif et engageant (ou promotion active) qui donne envie au joueur de participer.",
    )
    cta_label: str = Field(
        default="",
        max_length=32,
        description="Texte court du bouton d'action en majuscules (2 à 3 mots, ex: PARIER MAINTENANT).",
    )


class MarketingBriefV2(BaseModel):
    """Cahier des charges complet renvoyé par Gemini puis exporté en PDF."""

    brief_title: str = Field(..., description="Titre exécutif court du cahier des charges")
    brand_name: str = Field(..., description="Nom officiel de la marque cible")
    target_segment: str = Field(..., description="Nom exact du persona ciblé")
    eligible_critical_players: int = Field(..., ge=0, description="Joueurs critiques éligibles hors Jeu Responsable")
    responsible_gambling_excluded_count: int = Field(..., ge=0, description="Joueurs exclus pour drapeau Jeu Responsable")
    recommended_lever: str = Field(..., description="Levier marketing prioritaire")
    campaign_objective: str = Field(..., description="Objectif chiffré centré sur la réactivation des joueurs à risque")
    mechanics: list[str] = Field(..., min_length=1, description="Mécanique opérationnelle en USD")
    local_payment_integration: list[str] = Field(..., min_length=1, description="Moyens de paiement locaux à sécuriser")
    operational_instructions: list[str] = Field(..., min_length=1, description="Étapes claires pour l'équipe CRM")
    compliance_guardrails: list[str] = Field(..., min_length=1, description="Garde-fous Jeu Responsable et budget")
    featured_matches: list[MatchRecommendation] = Field(..., min_length=1, description="Matchs réels du flux légal")
    sms_draft: SmsCampaignDraft
    kpis: CampaignKPIs
    poster_copy: PosterCreativeCopy | None = Field(
        default=None,
        description="Copywriting publicitaire client dédié à l'affiche PNG (zéro jargon interne CRM).",
    )


class CampaignGenerateRequest(BaseModel):
    """Paramètres envoyés depuis le formulaire « Nouvelle campagne »."""

    target_persona: str = Field(default="ALL", min_length=2, max_length=120)
    risk_scope: Literal["Critique", "Modéré", "at_risk"] = "Critique"
    featured_match_id: str | None = Field(default=None, max_length=120)
    lever: str = Field(default="Réactivation Match Phare & Rétention", min_length=2, max_length=120)
    promo_note: str | None = Field(default=None, max_length=200)
    language: Literal["fr", "en"] = "fr"
    use_prod_fallback: bool = False


class CampaignSmsUpdateRequest(BaseModel):
    """Nouveau texte SMS saisi manuellement par le marketeur."""

    sms_text: str = Field(min_length=10, max_length=480)


class EmailScheduleCreate(BaseModel):
    """Création d'un envoi e-mail récurrent."""

    recipient_email: str = Field(min_length=5, max_length=160)
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"
    include_pdf: bool = True
    include_excel: bool = True


class EmailSendNowRequest(BaseModel):
    """Demande d'envoi immédiat (test ponctuel ou diffusion aux destinataires actifs)."""

    recipient_email: str | None = Field(default=None, max_length=160)
    campaign_id: str | None = Field(default=None, max_length=64)
