-- Migration 001 : Socle Multi-Tenant V2 (compatible SQLite dev & PostgreSQL prod)
-- Chaque entité métier porte un tenant_id pour isoler Primebet, Wandabet, etc.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    domain TEXT NOT NULL,
    country_code TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    primary_color TEXT NOT NULL DEFAULT '#B10036',
    secondary_color TEXT NOT NULL DEFAULT '#18181B',
    logo_path TEXT NOT NULL DEFAULT '',
    payment_methods_json TEXT NOT NULL DEFAULT '[]',
    scraper_adapter TEXT NOT NULL DEFAULT 'flexbet_api',
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    email TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('group_admin', 'brand_manager', 'crm_operator')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS player_events (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    player_ref TEXT NOT NULL,
    event_type TEXT NOT NULL, -- bet_placed, deposit, withdrawal, payment_failed, login
    vertical TEXT NOT NULL DEFAULT 'sportsbook', -- sportsbook, casino, crash
    amount_usd REAL NOT NULL DEFAULT 0.0,
    payment_method TEXT NULL,
    event_status TEXT NOT NULL DEFAULT 'success',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    event_at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_player_events_tenant_player_time
    ON player_events (tenant_id, player_ref, event_at_utc);

CREATE TABLE IF NOT EXISTS matches (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    external_match_id TEXT NOT NULL,
    competition TEXT NOT NULL,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    kickoff_at_utc TEXT NULL,
    match_status TEXT NOT NULL DEFAULT 'upcoming', -- upcoming, live, finished
    match_url TEXT NULL,
    pre_match_stats_json TEXT NOT NULL DEFAULT '{}',
    updated_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tenant_id, external_match_id)
);

CREATE INDEX IF NOT EXISTS idx_matches_tenant_status
    ON matches (tenant_id, match_status, kickoff_at_utc);

CREATE TABLE IF NOT EXISTS odds_snapshots (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    match_id TEXT NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    odd_1 REAL NULL,
    odd_x REAL NULL,
    odd_2 REAL NULL,
    captured_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS promotions (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Other',
    summary TEXT NOT NULL DEFAULT '',
    promo_url TEXT NULL,
    is_free_bet INTEGER NOT NULL DEFAULT 0,
    updated_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tenant_id, title)
);

CREATE TABLE IF NOT EXISTS casino_games (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Crash Games',
    min_stake_usd REAL NULL,
    max_win_usd REAL NULL,
    game_url TEXT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    updated_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tenant_id, name)
);

CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    target_segment TEXT NOT NULL,
    brief_json TEXT NOT NULL,
    sms_text TEXT NOT NULL DEFAULT '',
    sms_target_url TEXT NULL,
    sms_promo_url TEXT NULL,
    banner_image_path TEXT NULL,
    pdf_path TEXT NULL,
    model_used TEXT NOT NULL DEFAULT '',
    created_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS email_schedules (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    recipient_email TEXT NOT NULL,
    frequency TEXT NOT NULL CHECK (frequency IN ('daily', 'weekly', 'monthly')),
    include_pdf INTEGER NOT NULL DEFAULT 1,
    include_sms INTEGER NOT NULL DEFAULT 1,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_sent_at_utc TEXT NULL,
    created_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS model_registry (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    model_family TEXT NOT NULL, -- temporal_churn, survival_cox, persona_kmeans
    version TEXT NOT NULL,
    window_days INTEGER NOT NULL DEFAULT 21,
    horizon_days INTEGER NOT NULL DEFAULT 21,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    artifact_path TEXT NOT NULL,
    is_production INTEGER NOT NULL DEFAULT 0,
    trained_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
