export interface Tenant {
  id: string;
  slug: string;
  name: string;
  domain: string;
  country_code: string;
  currency: string;
  primary_color: string;
  secondary_color: string;
  payment_methods: string[];
  scraper_adapter: string;
  is_active: boolean;
}

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  tenant_slug: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

export interface WorkspaceCounts {
  matches: number;
  promotions: number;
  player_events: number;
}

export interface WorkspaceContext {
  tenant: Tenant;
  user: AuthUser;
  counts: WorkspaceCounts;
}

export interface PersonaSummary {
  persona: string;
  players_count: number;
  avg_risk_pct: number;
  avg_bet_usd: number;
  avg_stake_usd: number;
  critical_count: number;
  moderate_count: number;
  low_count: number;
}

export interface ActiveModelInfo {
  model_id: string;
  model_family: string;
  version: string;
  trained_at_utc: string;
  metrics: Record<string, unknown>;
}

export interface ChurnSummary {
  tenant_slug: string;
  has_model: boolean;
  active_model: ActiveModelInfo | null;
  totals: {
    total_players: number;
    eligible_marketing: number;
    excluded_rg: number;
  };
  by_persona: PersonaSummary[];
  by_risk_level: Record<string, number>;
}

export interface ChurnTarget {
  player_ref: string;
  persona: string;
  risk_level: string;
  churn_risk_pct: number;
  predicted_horizon: string;
  top_reasons: string[];
  avg_bet_usd: number;
  total_stake_usd: number;
  days_since_last_activity: number;
  payment_failures: number;
  payment_method: string;
  responsible_gambling_flag: boolean;
  scored_at_utc: string;
}

export interface ChurnTargetsResponse {
  tenant_slug: string;
  exclude_rg: boolean;
  only_rg?: boolean;
  pagination: {
    limit: number;
    offset: number;
  };
  total_matching: number;
  returned_count: number;
  targets: ChurnTarget[];
}

export interface PlayersImportResponse {
  tenant_slug: string;
  rows_imported: number;
  unique_profiles: number;
  dataset_path: string;
}

export interface ChurnTrainResponse {
  tenant_slug: string;
  model_id: string;
  version: string;
  model_family: string;
  scored_players_count: number;
  metrics: Record<string, unknown>;
  trained_at_utc: string;
}
