/**
 * Cache mémoire client Stale-While-Revalidate pour navigation instantanée entre écrans.
 */

interface CacheEntry<T> {
  data: T;
  updatedAt: number;
}

const _STORE = new Map<string, CacheEntry<unknown>>();

export function getCache<T>(key: string): T | null {
  const hit = _STORE.get(key);
  if (!hit) return null;
  return hit.data as T;
}

export function setCache<T>(key: string, data: T): void {
  _STORE.set(key, { data, updatedAt: Date.now() });
}

export function invalidateCache(prefix?: string): void {
  if (!prefix) {
    _STORE.clear();
    return;
  }
  for (const key of Array.from(_STORE.keys())) {
    if (key.startsWith(prefix)) {
      _STORE.delete(key);
    }
  }
}
