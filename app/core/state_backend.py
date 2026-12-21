"""Adaptateur d'état partagé pour la scalabilité multi-serveurs (Redis + repli RAM local).

Pourquoi ce fichier existe :
- En local (1 seul serveur Windows), tout marche en mémoire vive (RAM) sans installer Redis.
- En production (plusieurs workers / serveurs), brancher `REDIS_URL` permet de partager
  le cache et la protection anti brute-force entre tous les processus.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict
from typing import Any

logger = logging.getLogger(__name__)


def _connect_redis(redis_url: str) -> Any | None:
    """Tente une connexion Redis rapide ; renvoie `None` si indisponible ou non installé."""
    clean = (redis_url or "").strip()
    if not clean:
        return None
    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        client = redis.Redis.from_url(
            clean,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        client.ping()
        return client
    except Exception as exc:
        logger.debug("Redis indisponible (%s) : repli automatique en RAM locale.", exc)
        return None


class SharedCache:
    """Cache clé-valeur JSON avec durée de vie (TTL), partagé via Redis ou RAM locale."""

    def __init__(self, redis_url: str = "") -> None:
        self._lock = threading.Lock()
        self._local: dict[str, tuple[float, Any]] = {}
        self._redis = _connect_redis(redis_url)

    @property
    def backend_name(self) -> str:
        """Indique si le cache tourne sur Redis ou en mémoire locale."""
        return "redis" if self._redis is not None else "memory"

    def get_json(self, key: str, allow_stale: bool = False) -> tuple[Any | None, bool]:
        """Retourne `(valeur, est_frais)`. Si `allow_stale=True`, renvoie aussi une entrée expirée."""
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                if raw:
                    return json.loads(raw), True
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            hit = self._local.get(key)
            if hit is None:
                return None, False
            expires_at, data = hit
            if now < expires_at:
                return data, True
            if allow_stale:
                return data, False
            self._local.pop(key, None)
            return None, False

    def set_json(self, key: str, value: Any, ttl_seconds: float) -> None:
        """Mémorise une valeur JSON pour `ttl_seconds` secondes."""
        expires_at = time.monotonic() + max(1.0, float(ttl_seconds))
        with self._lock:
            self._local[key] = (expires_at, value)
        if self._redis is not None:
            try:
                self._redis.setex(key, max(1, int(ttl_seconds)), json.dumps(value))
            except Exception:
                pass

    def delete(self, key: str) -> None:
        """Supprime une entrée du cache (RAM et Redis si actif)."""
        with self._lock:
            self._local.pop(key, None)
        if self._redis is not None:
            try:
                self._redis.delete(key)
            except Exception:
                pass


class DistributedRateLimiter:
    """Limiteur d'échecs de connexion compatible multi-workers (Redis INCR ou fenêtre RAM)."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 300, redis_url: str = "") -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()
        self._redis = _connect_redis(redis_url)

    def _prune_local(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window_seconds
        recent = [ts for ts in self._failures[key] if ts >= cutoff]
        if recent:
            self._failures[key] = recent
        else:
            self._failures.pop(key, None)
        return recent

    def is_blocked(self, key: str) -> bool:
        """Renvoie True si la clé a atteint le nombre maximal d'échecs sur la fenêtre."""
        if self._redis is not None:
            try:
                val = self._redis.get(f"ratelimit:{key}")
                return int(val or 0) >= self.max_failures
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            return len(self._prune_local(key, now)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        """Enregistre un nouvel échec de connexion."""
        if self._redis is not None:
            try:
                rkey = f"ratelimit:{key}"
                count = int(self._redis.incr(rkey))
                # Fenêtre fixe : on ne pose le TTL qu'au 1er échec pour éviter un blocage infini.
                if count == 1:
                    self._redis.expire(rkey, self.window_seconds)
                return
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            recent = self._prune_local(key, now)
            recent.append(now)
            self._failures[key] = recent

    def reset(self, key: str) -> None:
        """Efface le compteur après une connexion réussie."""
        if self._redis is not None:
            try:
                self._redis.delete(f"ratelimit:{key}")
            except Exception:
                pass
        with self._lock:
            self._failures.pop(key, None)
