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
