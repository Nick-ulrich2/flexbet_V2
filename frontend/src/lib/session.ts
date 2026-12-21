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
 * - En cas de renvoi immédiat vers `/login`, quoi vérifier ? Que la clé
 *   `flexbet_v2_session` contient bien `token`, `user.tenant_slug` et `tenant.slug`.
 */

import type { AuthUser, Tenant } from "./types";

// Ne pas renommer cette clé pour ne pas déconnecter les sessions locales existantes.
const SESSION_STORAGE_KEY = "flexbet_v2_session";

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
  } catch {
    // Ignore les erreurs si le navigateur bloque le stockage (ex : navigation privée stricte).
  }
}

export function readSession(): StoredSession | null {
  if (typeof window === "undefined") {
    return null;
  }

  try {
    const storedJsonText =
      window.sessionStorage.getItem(SESSION_STORAGE_KEY) ||
      window.localStorage.getItem(SESSION_STORAGE_KEY);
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

    return parsedSession as StoredSession;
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
