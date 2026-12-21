"""Client chargé d'appeler Google Gemini et de vérifier la réponse reçue.

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/services/strategy_service.py`, déclenché quand
  un marketeur clique sur « Générer la campagne IA » sur la page `/campaigns`
  (`POST /api/v1/workspace/{slug}/campaigns/generate`).
- Où va le résultat ? La réponse JSON validée (`MarketingBriefV2`) est enregistrée
  dans la table SQL `campaigns` puis transformée en PDF, Excel et SMS modifiable.
- En cas de bug, quoi vérifier en premier ?
  1. Que `GEMINI_API_KEY` est bien renseignée et valide dans `.env`.
  2. La connexion Internet / les quotas Google AI Studio (erreur 429 ou 503).
  3. `GEMINI_TIMEOUT_MS` (25 secondes par défaut) si l'appel met trop de temps.

Pour éviter que l'IA écrive n'importe quoi, on lui impose un format strict (`response_schema`).
Si le premier modèle est trop lent ou en panne, on passe automatiquement au suivant.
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
    """Envoie une demande à Gemini, valide la réponse et renvoie `(resultat_propre, nom_du_modele)`."""
    app_settings = settings or get_settings()
    if not app_settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY manquante dans .env.")

    # On fixe un temps maximum d'attente pour éviter qu'un appel lent ne bloque l'API.
    gemini_client = genai.Client(
        api_key=app_settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=app_settings.gemini_timeout_ms),
    )

    # On prépare la liste des modèles à essayer dans l'ordre.
    requested_models: list[str] = []
    if use_prod_fallback:
        requested_models.extend(app_settings.gemini_prod_models)
        requested_models.append(app_settings.gemini_dev_model)
    else:
        requested_models.append(app_settings.gemini_dev_model)
        requested_models.extend(app_settings.gemini_prod_models)

    # Modèles de secours fiables au cas où ceux du fichier .env seraient indisponibles.
    requested_models.append("gemini-2.5-flash")
    requested_models.append("gemini-2.5-flash-lite")

    # On enlève les doublons et les noms vides, et on garde au maximum 3 essais.
    models_to_try: list[str] = []
    for model_name in requested_models:
        if model_name and model_name not in models_to_try:
            models_to_try.append(model_name)
        if len(models_to_try) == 3:
            break

    # Température basse (0.2) = l'IA reste sage et suit bien les faits donnés.
    generation_config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=temperature,
        response_mime_type="application/json",
        response_schema=response_schema,
    )

    last_error: Exception | None = None
    for attempt_index, current_model_name in enumerate(models_to_try):
        has_another_model = attempt_index < len(models_to_try) - 1
        try:
            api_response = gemini_client.models.generate_content(
                model=current_model_name,
                contents=user_prompt,
                config=generation_config,
            )
            if not api_response.text:
                raise RuntimeError("Réponse vide renvoyée par l'API Gemini.")

            # On vérifie que chaque champ attendu est bien présent et du bon type.
            validated_result = response_schema.model_validate_json(api_response.text)
            return validated_result, current_model_name

        except ValidationError as error:
            last_error = error
            logger.warning("Format invalide renvoyé par %s : %s", current_model_name, error)
            if has_another_model:
                continue

        except (ValueError, RuntimeError, OSError) as error:
            last_error = error
            logger.warning("Échec Gemini sur %s : %s", current_model_name, error)
            if has_another_model:
                time.sleep(1.0)

        except Exception as error:
            last_error = error
            logger.warning("Erreur API Gemini (%s) sur %s : %s", type(error).__name__, current_model_name, error)
            error_message = str(error).upper()
            # Si la clé API elle-même est refusée, inutile de perdre du temps avec un autre modèle.
            if "API_KEY" in error_message or "INVALID_ARGUMENT" in error_message:
                break
            if has_another_model:
                time.sleep(1.0)

    raise RuntimeError(f"Échec Gemini ({models_to_try}) : {last_error}")
