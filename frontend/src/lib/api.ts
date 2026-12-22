/**
 * Pont unique entre le frontend Next.js (port 3000) et le backend FastAPI (port 8000).
 *
 * CONTEXTE DANS LE PROJET :
 * - Qui utilise ce fichier ? Toutes les pages (`login`, `dashboard`, `matches`,
 *   `campaigns`, `emails`, `platforms`) et la barre latérale `AppShell.tsx`.
 * - Pourquoi tout centraliser ici ? Pour ne jamais répéter `fetch(...)`, la gestion
 *   des erreurs FastAPI ni l'URL de l'API dans chaque écran.
 * - En cas d'erreur « Impossible de joindre le serveur API », quoi vérifier en premier ?
 *   1. Que FastAPI tourne bien sur `http://127.0.0.1:8000` (ou `NEXT_PUBLIC_API_URL`).
 *   2. Que ton adresse frontend est autorisée dans `CORS_ORIGINS` du `.env` backend.
 */

import type {
  ActiveSportsCatalogResponse,
  CampaignGenerateResponse,
  CampaignListResponse,
  ChurnSummary,
  ChurnTargetsResponse,
  ChurnTrainResponse,
  EmailScheduleItem,
  EmailSchedulesResponse,
  EmailSendNowResponse,
  LoginResponse,
  MarketSnapshotResponse,
  PlayersImportResponse,
  ScrapeResultResponse,
  Tenant,
  WorkspaceContext,
} from "./types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") || "http://127.0.0.1:8000";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

interface FastApiValidationItem {
  msg?: string;
}

function extractErrorMessage(payload: unknown, defaultErrorMessage: string): string {
  if (!payload || typeof payload !== "object") {
    return defaultErrorMessage;
  }

  const errorDetail = (payload as { detail?: unknown }).detail;
  if (typeof errorDetail === "string" && errorDetail.trim()) {
    return errorDetail;
  }

  if (Array.isArray(errorDetail) && errorDetail.length > 0) {
    const firstValidationError = errorDetail[0] as FastApiValidationItem;
    if (firstValidationError?.msg) {
      return firstValidationError.msg.replace(/^Value error,\s*/i, "");
    }
  }

  return defaultErrorMessage;
}

async function apiRequest<T>(path: string, requestOptions: RequestInit = {}): Promise<T> {
  const headers = new Headers(requestOptions.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (requestOptions.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...requestOptions,
      headers,
      credentials: "include",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Impossible de joindre le serveur API. Vérifiez que FastAPI tourne sur le port 8000.",
      0
    );
  }

  let responseBody: unknown = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      responseBody = await response.json();
    } catch {
      responseBody = null;
    }
  }

  if (!response.ok) {
    const defaultErrorMessage = `Erreur serveur (${response.status}).`;
    throw new ApiError(extractErrorMessage(responseBody, defaultErrorMessage), response.status);
  }

  return responseBody as T;
}

export async function fetchTenants(): Promise<Tenant[]> {
  const data = await apiRequest<{ tenants: Tenant[] }>("/api/v1/tenants", {
    method: "GET",
  });
  return data.tenants ?? [];
}

export async function createTenant(
  token: string,
  payload: {
    slug: string;
    name: string;
    domain: string;
    country_code: string;
    currency: string;
    primary_color: string;
    secondary_color?: string;
    payment_methods: string[];
    manager_email?: string;
    manager_password?: string;
    manager_full_name?: string;
  }
): Promise<Tenant> {
  return apiRequest<Tenant>("/api/v1/tenants", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
  });
}

export async function loginWithBrand(payload: {
  tenant_slug: string;
  email: string;
  password: string;
  remember_me?: boolean;
}): Promise<LoginResponse> {
  return apiRequest<LoginResponse>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function logoutSession(token: string): Promise<void> {
  await apiRequest<{ status: string }>("/api/v1/auth/logout", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });
}

export async function fetchWorkspaceContext(
  slug: string,
  token: string
): Promise<WorkspaceContext> {
  return apiRequest<WorkspaceContext>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/context`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function fetchChurnSummary(
  slug: string,
  token: string
): Promise<ChurnSummary> {
  return apiRequest<ChurnSummary>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/churn/summary`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function fetchChurnTargets(
  slug: string,
  token: string,
  options: {
    excludeRg?: boolean;
    onlyRg?: boolean;
    riskLevel?: string;
    persona?: string;
    search?: string;
    limit?: number;
    offset?: number;
  } = {}
): Promise<ChurnTargetsResponse> {
  const params = new URLSearchParams();
  if (options.excludeRg !== undefined) {
    params.set("exclude_rg", String(options.excludeRg));
  }
  if (options.onlyRg !== undefined) {
    params.set("only_rg", String(options.onlyRg));
  }
  if (options.riskLevel) {
    params.set("risk_level", options.riskLevel);
  }
  if (options.persona) {
    params.set("persona", options.persona);
  }
  if (options.search && options.search.trim()) {
    params.set("search", options.search.trim());
  }
  params.set("limit", String(options.limit ?? 50));
  if (options.offset) {
    params.set("offset", String(options.offset));
  }

  return apiRequest<ChurnTargetsResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/churn/targets?${params.toString()}`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function trainChurnModel(
  slug: string,
  token: string
): Promise<ChurnTrainResponse> {
  return apiRequest<ChurnTrainResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/churn/train`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function downloadTargetsCsv(
  slug: string,
  token: string,
  options: {
    excludeRg?: boolean;
    onlyRg?: boolean;
    riskLevel?: string;
    persona?: string;
    search?: string;
  } = {}
): Promise<string> {
  const params = new URLSearchParams();
  if (options.excludeRg !== undefined) {
    params.set("exclude_rg", String(options.excludeRg));
  }
  if (options.onlyRg !== undefined) {
    params.set("only_rg", String(options.onlyRg));
  }
  if (options.riskLevel) {
    params.set("risk_level", options.riskLevel);
  }
  if (options.persona) {
    params.set("persona", options.persona);
  }
  if (options.search && options.search.trim()) {
    params.set("search", options.search.trim());
  }

  const url = `${API_BASE_URL}/api/v1/workspace/${encodeURIComponent(slug)}/churn/targets/export?${params.toString()}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch {
    throw new ApiError(
      "Impossible de joindre le serveur API pour l'export CSV.",
      0
    );
  }

  if (!response.ok) {
    throw new ApiError(
      `Échec du téléchargement CSV (${response.status}).`,
      response.status
    );
  }

  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename="([^"]+)"/i.exec(disposition);
  const filename = match?.[1] || `${slug}_joueurs.csv`;
  const blob = await response.blob();
  const blobUrl = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(blobUrl);
  return filename;
}

export async function importPlayersCsv(
  slug: string,
  token: string,
  csvContent: string
): Promise<PlayersImportResponse> {
  return apiRequest<PlayersImportResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/players/import`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ csv_content: csvContent }),
    }
  );
}

export async function fetchMarketSnapshot(
  slug: string,
  token: string,
  limit = 1500
): Promise<MarketSnapshotResponse> {
  return apiRequest<MarketSnapshotResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/market?limit=${limit}`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function fetchActiveSportsCatalog(
  slug: string,
  token: string
): Promise<ActiveSportsCatalogResponse> {
  return apiRequest<ActiveSportsCatalogResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/market/sports`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function refreshSportsFeed(
  slug: string,
  token: string,
  mode: "fast" | "full" | "all" = "full",
  sportKey?: string
): Promise<ScrapeResultResponse> {
  const params = new URLSearchParams({ mode });
  if (sportKey && sportKey.trim()) {
    params.set("sport_key", sportKey.trim());
  }
  return apiRequest<ScrapeResultResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/scrape?${params.toString()}`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function fetchCampaigns(
  slug: string,
  token: string
): Promise<CampaignListResponse> {
  return apiRequest<CampaignListResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/campaigns`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function generateCampaign(
  slug: string,
  token: string,
  payload: {
    target_persona: string;
    risk_scope?: "Critique" | "Modéré" | "at_risk";
    featured_match_id?: string;
    lever: string;
    promo_note?: string;
    language?: "fr" | "en";
    use_prod_fallback?: boolean;
  }
): Promise<CampaignGenerateResponse> {
  return apiRequest<CampaignGenerateResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/campaigns/generate`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
    }
  );
}

export async function downloadCampaignExport(
  slug: string,
  token: string,
  campaignId: string,
  kind: "pdf" | "excel" | "poster"
): Promise<string> {
  const url = `${API_BASE_URL}/api/v1/workspace/${encodeURIComponent(slug)}/campaigns/${encodeURIComponent(campaignId)}/${kind}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });
  } catch {
    throw new ApiError(
      "Impossible de joindre le serveur API pour le téléchargement.",
      0
    );
  }

  if (!response.ok) {
    throw new ApiError(
      `Échec du téléchargement ${kind.toUpperCase()} (${response.status}).`,
      response.status
    );
  }

  const blob = await response.blob();
  const ext = kind === "pdf" ? "pdf" : kind === "poster" ? "png" : "xlsx";
  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename="([^"]+)"/i.exec(disposition);
  const filename = match?.[1] || `${slug}_${campaignId}.${ext}`;
  const blobUrl = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(blobUrl);
  return filename;
}

export async function fetchCampaignPosterUrl(
  slug: string,
  token: string,
  campaignId: string
): Promise<string | null> {
  const url = `${API_BASE_URL}/api/v1/workspace/${encodeURIComponent(slug)}/campaigns/${encodeURIComponent(campaignId)}/poster`;
  try {
    const response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });
    if (!response.ok) {
      return null;
    }
    const blob = await response.blob();
    return window.URL.createObjectURL(blob);
  } catch {
    return null;
  }
}

export async function fetchEmailSchedules(
  slug: string,
  token: string
): Promise<EmailSchedulesResponse> {
  return apiRequest<EmailSchedulesResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/email-schedules`,
    {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function createEmailSchedule(
  slug: string,
  token: string,
  payload: {
    recipient_email: string;
    frequency: "daily" | "weekly" | "monthly";
    include_pdf: boolean;
    include_excel: boolean;
  }
): Promise<EmailScheduleItem> {
  return apiRequest<EmailScheduleItem>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/email-schedules`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
    }
  );
}

export async function deleteEmailSchedule(
  slug: string,
  token: string,
  scheduleId: string
): Promise<void> {
  await apiRequest<{ status: string }>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/email-schedules/${encodeURIComponent(scheduleId)}`,
    {
      method: "DELETE",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );
}

export async function sendCampaignEmailNow(
  slug: string,
  token: string,
  payload: {
    recipient_email?: string;
    campaign_id?: string;
  }
): Promise<EmailSendNowResponse> {
  return apiRequest<EmailSendNowResponse>(
    `/api/v1/workspace/${encodeURIComponent(slug)}/email-schedules/send-now`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify(payload),
    }
  );
}

export async function downloadEmailPreviewEml(
  slug: string,
  token: string,
  filename: string
): Promise<void> {
  const url = `${API_BASE_URL}/api/v1/workspace/${encodeURIComponent(slug)}/email-schedules/eml/${encodeURIComponent(filename)}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method: "GET",
      credentials: "include",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });
  } catch {
    throw new ApiError(
      "Impossible de joindre le serveur API pour télécharger l'aperçu e-mail.",
      0
    );
  }
  if (!response.ok) {
    throw new ApiError(
      `Impossible de télécharger l'aperçu (.eml) (${response.status}).`,
      response.status
    );
  }
  const blob = await response.blob();
  const blobUrl = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(blobUrl);
}

export async function updateCampaignSms(
  slug: string,
  token: string,
  campaignId: string,
  smsText: string
): Promise<{
  campaign_id: string;
  tenant_slug: string;
  sms_text: string;
  sms_meta: { char_count: number; gsm_segments: number; exceeds_single_sms: boolean };
}> {
  return apiRequest(
    `/api/v1/workspace/${encodeURIComponent(slug)}/campaigns/${encodeURIComponent(campaignId)}/sms`,
    {
      method: "PATCH",
      headers: {
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ sms_text: smsText }),
    }
  );
}
