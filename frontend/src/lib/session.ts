/**
 * Sauvegarde et lecture de la session utilisateur dans le navigateur.
 *
 * CONTEXTE DANS LE PROJET :
 * - Qui utilise ce fichier ? La page `/login` (pour enregistrer la session après
 *   connexion) et toutes les pages protégées (`/dashboard`, `/matches`, `/campaigns`,
 *   `/emails`, `/platforms`) pour savoir qui est connecté et sur quelle plateforme.
 * - Comment marche « Se souvenir de moi » ?
 *   - Coché → `localStorage` (reste connecté même si tu fermes le navigateur).
 *   - Non coché → `sessionStorage` (déconnecté dès que tu fermes l'onglet).
 * - Migration transparente : si une ancienne clé `flexbet_v2_session` existe encore,
 *   `readSession()` la recopie automatiquement vers `koraiq_session` sans déconnecter.
 */

import type { AuthUser, Tenant } from "./types";

const SESSION_STORAGE_KEY = "koraiq_session";
const LEGACY_SESSION_STORAGE_KEY = "flexbet_v2_session";

export interface StoredSession {
  token: string;
  user: AuthUser;
  tenant: Tenant;
  rememberMe?: boolean;
}

export function saveSession(session: StoredSession, rememberMe?: boolean): void {
  if (typeof window === "undefined") {
    return;
  }

  const shouldStayConnected = rememberMe ?? Boolean(session.rememberMe);
  const serializedSession = JSON.stringify({ ...session, rememberMe: shouldStayConnected });

  try {
    if (shouldStayConnected) {
      window.localStorage.setItem(SESSION_STORAGE_KEY, serializedSession);
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    } else {
      window.sessionStorage.setItem(SESSION_STORAGE_KEY, serializedSession);
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    }
    window.localStorage.removeItem(LEGACY_SESSION_STORAGE_KEY);
    window.sessionStorage.removeItem(LEGACY_SESSION_STORAGE_KEY);
  } catch {
    // Ignore les erreurs si le navigateur bloque le stockage (ex : navigation privée stricte).
  }
}

export function readSession(): StoredSession | null {
  if (typeof window === "undefined") {
    return null;
  }

  try {
    let storedJsonText =
      window.sessionStorage.getItem(SESSION_STORAGE_KEY) ||
      window.localStorage.getItem(SESSION_STORAGE_KEY);

    let cameFromLegacyKey = false;
    if (!storedJsonText) {
      const legacySession = window.sessionStorage.getItem(LEGACY_SESSION_STORAGE_KEY);
      const legacyLocal = window.localStorage.getItem(LEGACY_SESSION_STORAGE_KEY);
      storedJsonText = legacySession || legacyLocal;
      cameFromLegacyKey = Boolean(storedJsonText);
    }

    if (!storedJsonText) {
      return null;
    }

    const parsedSession = JSON.parse(storedJsonText) as Partial<StoredSession>;
    const hasRequiredFields =
      Boolean(parsedSession?.token) &&
      Boolean(parsedSession?.user?.tenant_slug) &&
      Boolean(parsedSession?.tenant?.slug);
    if (!hasRequiredFields) {
      return null;
    }

    const validSession = parsedSession as StoredSession;
    if (cameFromLegacyKey) {
      saveSession(validSession, validSession.rememberMe);
    }
    return validSession;
  } catch {
    return null;
  }
}

export function clearSession(): void {
  if (typeof window === "undefined") {
    return;
  }

  try {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    window.localStorage.removeItem(LEGACY_SESSION_STORAGE_KEY);
    window.sessionStorage.removeItem(LEGACY_SESSION_STORAGE_KEY);
  } catch {
    // Ignore les erreurs de stockage navigateur.
  }
}

export function getBrandLogoPath(slug?: string): string {
  if (slug === "plateforme-bet-2") {
    return "/brands/platform-2.png";
  }
  return "/brands/koraiq.png";
}
