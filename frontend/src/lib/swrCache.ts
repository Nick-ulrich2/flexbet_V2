/**
 * Cache mémoire rapide côté navigateur pour changer de page instantanément.
 *
 * CONTEXTE DANS LE PROJET :
 * - Qui utilise ce fichier ? Les pages `/dashboard`, `/matches`, `/campaigns`,
 *   `/emails` et `/platforms`, ainsi que `AppShell.tsx`.
 * - Pourquoi c'est utile ? Quand tu quittes `/dashboard` pour `/matches` puis tu
 *   reviens, on réaffiche tout de suite les dernières données gardées en mémoire
 *   (sans écran blanc), pendant qu'on recharge les chiffres frais en arrière-plan.
 * - Où sont gardées les données ? Uniquement dans la RAM de l'onglet actif (tout
 *   se vide automatiquement si tu appuies sur F5).
 * - En cas de chiffres figés après une modification, quoi vérifier ? Qu'on a bien
 *   appelé `invalidateCache(...)` juste après l'action (ex : après un import CSV).
 */

interface CacheEntry<T> {
  data: T;
  updatedAt: number;
}

const memoryCacheStore = new Map<string, CacheEntry<unknown>>();

export function getCache<T>(cacheKey: string): T | null {
  const cachedEntry = memoryCacheStore.get(cacheKey);
  if (!cachedEntry) {
    return null;
  }
  return cachedEntry.data as T;
}

export function setCache<T>(cacheKey: string, data: T): void {
  memoryCacheStore.set(cacheKey, { data, updatedAt: Date.now() });
}

export function invalidateCache(keyPrefix?: string): void {
  // Sans préfixe, on vide absolument tout le cache mémoire (ex : à la déconnexion).
  if (!keyPrefix) {
    memoryCacheStore.clear();
    return;
  }

  for (const cacheKey of Array.from(memoryCacheStore.keys())) {
    if (cacheKey.startsWith(keyPrefix)) {
      memoryCacheStore.delete(cacheKey);
    }
  }
}
