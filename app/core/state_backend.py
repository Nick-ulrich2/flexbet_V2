"""Cache temporaire et compteur anti-brute-force (RAM locale ou Redis en production).

CONTEXTE DANS LE PROJET :
- Qui utilise `SharedCache` ? `app/services/collector_service.py` pour garder en mémoire
  le catalogue des compétitions The Odds API pendant 20 minutes (évite des appels lents
  et économise les crédits API).
- Qui utilise `DistributedRateLimiter` ? `app/services/auth_service.py` pour bloquer
  temporairement (5 min) quelqu'un qui rate son mot de passe 10 fois de suite sur `/login`.
- En local sur Windows : tu n'as RIEN à installer. Dès que `REDIS_URL` est vide dans
  `.env`, les deux classes utilisent automatiquement la mémoire vive (RAM) de Python.
- En cas de bug (cache figé ou utilisateur bloqué), quoi faire ? Redémarrer le serveur
  Python vide complètement le cache RAM local.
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
    """Essaie de se connecter à Redis si `REDIS_URL` est fourni ; sinon renvoie `None`."""
    cleaned_redis_url = (redis_url or "").strip()
    if not cleaned_redis_url:
        return None

    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        return None

    try:
        redis_client = redis.Redis.from_url(
            cleaned_redis_url,
            decode_responses=True,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        redis_client.ping()
        return redis_client
    except Exception as error:
        logger.debug("Redis indisponible (%s) : repli automatique en RAM locale.", error)
        return None


class SharedCache:
    """Mémorise des données JSON pendant un temps limité (`ttl_seconds`)."""

    def __init__(self, redis_url: str = "") -> None:
        self._lock = threading.Lock()
        # Dictionnaire RAM : cle -> (heure_expiration, valeur).
        self._local: dict[str, tuple[float, Any]] = {}
        self._redis = _connect_redis(redis_url)

    @property
    def backend_name(self) -> str:
        """Indique si ce cache tourne actuellement sur Redis ou en mémoire locale (RAM)."""
        return "redis" if self._redis is not None else "memory"

    def get_json(self, key: str, allow_stale: bool = False) -> tuple[Any | None, bool]:
        """Lit une valeur cachée et renvoie `(valeur, est_encore_fraiche)`.

        Si `allow_stale=True`, on peut renvoyer une vieille valeur le temps de recharger.
        """
        if self._redis is not None:
            try:
                cached_json_text = self._redis.get(key)
                if cached_json_text:
                    return json.loads(cached_json_text), True
            except Exception:
                pass

        current_time = time.monotonic()
        with self._lock:
            cached_entry = self._local.get(key)
            if cached_entry is None:
                return None, False

            expires_at, stored_value = cached_entry
            if current_time < expires_at:
                return stored_value, True
            if allow_stale:
                return stored_value, False

            self._local.pop(key, None)
            return None, False

    def set_json(self, key: str, value: Any, ttl_seconds: float) -> None:
        """Enregistre une valeur JSON pour `ttl_seconds` secondes."""
        safe_ttl = max(1.0, float(ttl_seconds))
        expires_at = time.monotonic() + safe_ttl
        with self._lock:
            self._local[key] = (expires_at, value)

        if self._redis is not None:
            try:
                self._redis.setex(key, int(safe_ttl), json.dumps(value))
            except Exception:
                pass

    def delete(self, key: str) -> None:
        """Efface une entrée du cache (RAM et Redis si branché)."""
        with self._lock:
            self._local.pop(key, None)
        if self._redis is not None:
            try:
                self._redis.delete(key)
            except Exception:
                pass


class DistributedRateLimiter:
    """Compte les échecs de connexion pour freiner les robots qui devinent les mots de passe."""

    def __init__(self, max_failures: int = 10, window_seconds: int = 300, redis_url: str = "") -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._failures: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()
        self._redis = _connect_redis(redis_url)

    def _prune_local(self, key: str, current_time: float) -> list[float]:
        """Supprime les vieux échecs hors de la fenêtre de temps (ex : plus vieux que 5 min)."""
        window_start_time = current_time - self.window_seconds
        recent_failure_times: list[float] = []
        for failure_time in self._failures[key]:
            if failure_time >= window_start_time:
                recent_failure_times.append(failure_time)

        if recent_failure_times:
            self._failures[key] = recent_failure_times
        else:
            self._failures.pop(key, None)

        return recent_failure_times

    def is_blocked(self, key: str) -> bool:
        """Renvoie True si cet utilisateur/IP a atteint le maximum d'essais ratés."""
        if self._redis is not None:
            try:
                redis_counter_key = f"ratelimit:{key}"
                stored_failure_count = self._redis.get(redis_counter_key)
                return int(stored_failure_count or 0) >= self.max_failures
            except Exception:
                pass

        current_time = time.monotonic()
        with self._lock:
            recent_failure_times = self._prune_local(key, current_time)
            return len(recent_failure_times) >= self.max_failures

    def record_failure(self, key: str) -> None:
        """Ajoute un nouvel échec de connexion au compteur."""
        if self._redis is not None:
            try:
                redis_counter_key = f"ratelimit:{key}"
                failure_count = int(self._redis.incr(redis_counter_key))
                # On pose la durée de blocage UNE seule fois au 1er échec (sinon blocage infini).
                if failure_count == 1:
                    self._redis.expire(redis_counter_key, self.window_seconds)
                return
            except Exception:
                pass

        current_time = time.monotonic()
        with self._lock:
            recent_failure_times = self._prune_local(key, current_time)
            recent_failure_times.append(current_time)
            self._failures[key] = recent_failure_times

    def reset(self, key: str) -> None:
        """Remet le compteur à zéro dès qu'une connexion réussit."""
        if self._redis is not None:
            try:
                redis_counter_key = f"ratelimit:{key}"
                self._redis.delete(redis_counter_key)
            except Exception:
                pass
        with self._lock:
            self._failures.pop(key, None)
