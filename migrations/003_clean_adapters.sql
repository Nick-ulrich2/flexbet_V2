-- Migration 003 : Aligne les marques actives sur le connecteur légal (sans scraping)

UPDATE tenants
SET scraper_adapter = 'legal_sports_feed'
WHERE scraper_adapter IN ('flexbet_primebet_adapter', 'wandabet_adapter', 'generic_adapter');
