"""Registre des connecteurs autorisés (flux sportifs légaux par plateforme)."""

from __future__ import annotations

from app.collector.adapters.legal_sports_adapter import LegalSportsFeedAdapter
from app.collector.base import BasePlatformScraper


def get_scraper_for_tenant(tenant_slug: str, adapter_name: str, **kwargs) -> BasePlatformScraper:
    """Instancie le connecteur légal configuré pour la marque."""
    adapters = {
        "legal_sports_feed": LegalSportsFeedAdapter,
    }
    adapter_cls = adapters.get(adapter_name)
    if adapter_cls is None:
        raise NotImplementedError(f"Adaptateur non reconnu : {adapter_name}")
    return adapter_cls(tenant_slug=tenant_slug, **kwargs)
