import type {
  ChurnSummary,
  ChurnTargetsResponse,
  ChurnTrainResponse,
  LoginResponse,
  PlayersImportResponse,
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

function extractErrorMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object") {
    return fallback;
  }
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as FastApiValidationItem;
    if (first?.msg) {
      return first.msg.replace(/^Value error,\s*/i, "");
    }
  }
  return fallback;
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Impossible de joindre le serveur API. Vérifiez que FastAPI tourne sur le port 8000.",
      0
    );
  }

  let data: unknown = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      data = await response.json();
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const fallback = `Erreur serveur (${response.status}).`;
    throw new ApiError(extractErrorMessage(data, fallback), response.status);
  }

  return data as T;
}

export async function fetchTenants(): Promise<Tenant[]> {
  const data = await apiRequest<{ tenants: Tenant[] }>("/api/v1/tenants", {
    method: "GET",
  });
  return data.tenants ?? [];
}

export async function loginWithBrand(payload: {
  tenant_slug: string;
  email: string;
  password: string;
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
