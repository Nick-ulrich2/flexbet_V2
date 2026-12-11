-- Migration 002 : Suivi asynchrone des collectes (scrape_jobs) et scores joueurs par marque

CREATE TABLE IF NOT EXISTS scrape_jobs (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK (mode IN ('fast', 'full')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'done', 'failed')),
    collected_counts_json TEXT NOT NULL DEFAULT '{}',
    stored_counts_json TEXT NOT NULL DEFAULT '{}',
    errors_json TEXT NOT NULL DEFAULT '[]',
    error_detail TEXT NULL,
    started_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at_utc TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_scrape_jobs_tenant_started
    ON scrape_jobs (tenant_id, started_at_utc DESC);

CREATE TABLE IF NOT EXISTS player_churn_scores (
    id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
    player_ref TEXT NOT NULL,
    persona TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    churn_risk_pct REAL NOT NULL,
    predicted_horizon TEXT NOT NULL DEFAULT 'Static snapshot (logs 2-3w pending)',
    top_reasons_json TEXT NOT NULL DEFAULT '[]',
    avg_bet_usd REAL NOT NULL DEFAULT 0.0,
    total_stake_usd REAL NOT NULL DEFAULT 0.0,
    days_since_last_activity REAL NOT NULL DEFAULT 0.0,
    payment_failures INTEGER NOT NULL DEFAULT 0,
    payment_method TEXT NOT NULL DEFAULT '',
    responsible_gambling_flag INTEGER NOT NULL DEFAULT 0,
    scored_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (tenant_id, player_ref)
);

CREATE INDEX IF NOT EXISTS idx_player_churn_tenant_risk
    ON player_churn_scores (tenant_id, risk_level, churn_risk_pct DESC);
