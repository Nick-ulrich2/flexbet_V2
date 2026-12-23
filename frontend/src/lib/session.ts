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
 * - Migration transparente : si une ancienne clé (`koraiq_session` ou
 *   `flexbet_v2_session`) existe encore, `readSession()` la recopie automatiquement
 *   vers `kora_session` sans déconnecter l'utilisateur.
 */

import type { AuthUser, Tenant } from "./types";

const SESSION_STORAGE_KEY = "kora_session";
const LEGACY_SESSION_STORAGE_KEYS = ["koraiq_session", "flexbet_v2_session"];

export interface StoredSession {
  token: string;
  user: AuthUser;
  tenant: Tenant;
  rememberMe?: boolean;
}

function removeLegacySessionKeys(): void {
  for (const legacyKey of LEGACY_SESSION_STORAGE_KEYS) {
    window.localStorage.removeItem(legacyKey);
    window.sessionStorage.removeItem(legacyKey);
  }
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
    removeLegacySessionKeys();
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
      for (const legacyKey of LEGACY_SESSION_STORAGE_KEYS) {
        const legacySession = window.sessionStorage.getItem(legacyKey);
        const legacyLocal = window.localStorage.getItem(legacyKey);
        const foundText = legacySession || legacyLocal;
        if (foundText) {
          storedJsonText = foundText;
          cameFromLegacyKey = true;
          break;
        }
      }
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
    removeLegacySessionKeys();
  } catch {
    // Ignore les erreurs de stockage navigateur.
  }
}

export function getBrandLogoPath(slug?: string): string {
  if (slug === "plateforme-bet-2") {
    return "/brands/platform-2.png";
  }
  return "/brands/kora.png?v=2";
}
