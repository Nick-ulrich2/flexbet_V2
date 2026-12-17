import type { AuthUser, Tenant } from "./types";

const SESSION_STORAGE_KEY = "flexbet_v2_session";

export interface StoredSession {
  token: string;
  user: AuthUser;
  tenant: Tenant;
  rememberMe?: boolean;
}

export function saveSession(session: StoredSession, rememberMe?: boolean): void {
  if (typeof window === "undefined") return;
  const persist = rememberMe ?? Boolean(session.rememberMe);
  const payload = JSON.stringify({ ...session, rememberMe: persist });
  try {
    if (persist) {
      window.localStorage.setItem(SESSION_STORAGE_KEY, payload);
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, payload);
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota errors cleanly in restricted browser contexts.
  }
}

export function readSession(): StoredSession | null {
  if (typeof window === "undefined") return null;
  try {
    const raw =
      window.sessionStorage.getItem(SESSION_STORAGE_KEY) ||
      window.localStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredSession>;
    if (!parsed?.token || !parsed?.user?.tenant_slug || !parsed?.tenant?.slug) {
      return null;
    }
    return parsed as StoredSession;
  } catch {
    return null;
  }
}

export function clearSession(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
  } catch {
    // Ignore storage errors cleanly.
  }
}

export function getBrandLogoPath(slug?: string): string {
  if (slug === "plateforme-bet-2") {
    return "/brands/platform-2.png";
  }
  return "/brands/flexbet.png";
}
