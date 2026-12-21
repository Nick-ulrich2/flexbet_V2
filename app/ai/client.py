"""Client Gemini pour obtenir des réponses JSON structurées et fiables (KoraIQ).

Au lieu de laisser l'IA écrire un texte libre qu'on risquerait de mal découper,
on lui impose un schéma Pydantic exact (`response_schema`). Si le premier modèle
est saturé (503) ou renvoie un JSON invalide, on bascule tout seul vers le suivant.
"""

from __future__ import annotations

import logging
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


def generate_structured_output(
    user_prompt: str,
    system_prompt: str,
    response_schema: type[T],
    temperature: float = 0.2,
    use_prod_fallback: bool = False,
    settings: Settings | None = None,
) -> tuple[T, str]:
    """Appelle Gemini avec validation stricte Pydantic et renvoie `(objet_valide, modele_utilise)`."""
    cfg = settings or get_settings()
    if not cfg.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY manquante dans .env.")

    client = genai.Client(
        api_key=cfg.gemini_api_key,
        http_options=types.HttpOptions(timeout=cfg.gemini_timeout_ms),
    )

    # Ordre des modèles essayés : rapide en dev, modèles plus riches d'abord en prod.
    raw_candidates = (
        [*cfg.gemini_prod_models, cfg.gemini_dev_model]
        if use_prod_fallback
        else [cfg.gemini_dev_model, *cfg.gemini_prod_models]
    )
    # Filet de sécurité final si les modèles configurés dans .env sont temporairement indisponibles.
    raw_candidates.extend(["gemini-2.5-flash", "gemini-2.5-flash-lite"])
    # On retire les doublons tout en gardant l'ordre de priorité, puis on borne à 3 modèles max.
    candidates = list(dict.fromkeys(m for m in raw_candidates if m))[:3]

    # Basse température (0.2) = réponses factuelles et régulières, moins d'inventions.
    gen_config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=response_schema,
    )

    last_error: Exception | None = None
    for idx, model_name in enumerate(candidates):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=gen_config,
            )
            if not response.text:
                raise RuntimeError("Réponse vide renvoyée par l'API Gemini.")
            # Vérifie que la réponse respecte exactement tous les champs attendus.
            parsed = response_schema.model_validate_json(response.text)
            return parsed, model_name
        except ValidationError as exc:
            last_error = exc
            logger.warning("Schéma invalide retourné par %s : %s", model_name, exc)
            if idx < len(candidates) - 1:
                continue
        except (ValueError, RuntimeError, OSError) as exc:
            last_error = exc
            logger.warning("Échec Gemini sur %s : %s", model_name, exc)
            if idx < len(candidates) - 1:
                time.sleep(1.0)
        except Exception as exc:
            last_error = exc
            logger.warning("Erreur API Gemini (%s) sur %s : %s", type(exc).__name__, model_name, exc)
            # Inutile d'essayer un autre modèle si la clé API elle-même est refusée.
            if "API_KEY" in str(exc).upper() or "INVALID_ARGUMENT" in str(exc).upper():
                break
            if idx < len(candidates) - 1:
                time.sleep(1.0)

    raise RuntimeError(f"Échec Gemini ({candidates}) : {last_error}")
