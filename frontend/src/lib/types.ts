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
  expires_in_minutes?: number;
  remember_me?: boolean;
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
  excluded_rg_count?: number;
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
  tab_counts?: {
    regular: number;
    moderate: number;
    urgent: number;
    never_contact: number;
  };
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

export interface MatchLiveScore {
  home: string | null;
  away: string | null;
  completed: boolean;
  last_update: string | null;
}

export interface MarketMatch {
  external_match_id: string;
  competition: string;
  home_team: string;
  away_team: string;
  kickoff_at_utc: string | null;
  match_status: string;
  match_url: string;
  odds: {
    "1": number | null;
    X: number | null;
    "2": number | null;
  };
  live_score?: MatchLiveScore | null;
  elapsed_minutes_est?: number | null;
  pre_match_stats: Record<string, unknown>;
}

export interface MarketSnapshotResponse {
  tenant_slug: string;
  pagination: {
    limit: number;
    offset: number;
  };
  counts: {
    matches: number;
    promotions: number;
    casino_games: number;
  };
  matches: MarketMatch[];
}

export interface OddsApiQuota {
  remaining: number | null;
  used: number | null;
  last_cost: number | null;
}

export interface ActiveSportItem {
  key: string;
  group: string;
  group_fr: string;
  title: string;
  description: string;
  loaded_matches: number;
}

export interface ActiveSportsCatalogResponse {
  tenant_slug: string;
  total_active_sports: number;
  sports: ActiveSportItem[];
  quota?: OddsApiQuota | null;
}

export interface ScrapeResultResponse {
  tenant_slug: string;
  mode: string;
  sport_key?: string | null;
  saved_at_utc: string;
  collected_counts: {
    matches: number;
    promotions: number;
    casino_games: number;
  };
  odds_snapshots_inserted: number;
  stored_counts: {
    matches: number;
    promotions: number;
    casino_games: number;
  };
  quota?: OddsApiQuota | null;
  errors: string[];
}

export interface MatchRecommendation {
  match_label: string;
  competition: string;
  kickoff_time_utc: string;
  suggested_odds_angle: string;
  campaign_hook: string;
}

export interface SmsCampaignDraft {
  sms_text: string;
  promo_placeholder_note: string;
  target_url: string;
  featured_match: string;
}

export interface CampaignKPIs {
  primary_metric: string;
  target_horizon_days: number;
  success_criteria: string[];
}

export interface MarketingBriefV2 {
  brief_title: string;
  brand_name: string;
  target_segment: string;
  eligible_critical_players: number;
  responsible_gambling_excluded_count: number;
  recommended_lever: string;
  campaign_objective: string;
  mechanics: string[];
  local_payment_integration: string[];
  operational_instructions: string[];
  compliance_guardrails: string[];
  featured_matches: MatchRecommendation[];
  sms_draft: SmsCampaignDraft;
  kpis: CampaignKPIs;
}

export interface CampaignGenerateResponse {
  campaign_id: string;
  tenant_slug: string;
  brand_name: string;
  model_used: string;
  exported_targets_count: number;
  pdf_path: string;
  excel_path: string;
  poster_path?: string;
  sms_meta: {
    char_count: number;
    segments_gsm7: number;
    encoding: string;
  };
  kpi_meta: Record<string, unknown>;
  brief: MarketingBriefV2;
  created_at_utc: string;
}

export interface CampaignItem {
  campaign_id: string;
  title: string;
  target_segment: string;
  sms_text: string;
  sms_target_url: string;
  pdf_path: string;
  excel_path: string;
  poster_path?: string;
  exported_targets_count: number;
  model_used: string;
  brief: MarketingBriefV2;
  kpi_meta: Record<string, unknown>;
  created_at_utc: string;
}

export interface CampaignListResponse {
  tenant_slug: string;
  brand_name: string;
  campaigns: CampaignItem[];
}

export interface EmailScheduleItem {
  schedule_id: string;
  recipient_email: string;
  frequency: "daily" | "weekly" | "monthly";
  include_pdf: boolean;
  include_excel: boolean;
  is_active: boolean;
  last_sent_at_utc: string | null;
  created_at_utc: string;
}

export interface EmailSchedulesResponse {
  tenant_slug: string;
  smtp_configured?: boolean;
  schedules: EmailScheduleItem[];
}

export interface EmailSendNowResponse {
  tenant_slug: string;
  brand_name: string;
  campaign_id: string;
  sent_count: number;
  status?: string;
  mode?: string;
  eml_filename?: string;
  deliveries: Array<{
    recipient_email: string;
    status?: string;
    mode?: string;
    attachments: string[];
    eml_path?: string;
    eml_filename?: string;
    sent_at_utc: string;
  }>;
}
