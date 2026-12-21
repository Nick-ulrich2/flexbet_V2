"""Processus dédié au planificateur d'e-mails pour les déploiements multi-workers.

En production avec plusieurs workers FastAPI (`ENABLE_SCHEDULER=false` sur l'API),
un seul conteneur / service lance ce script afin qu'un rapport ne soit jamais
envoyé deux fois au même destinataire.
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings, normalize_database_url
from app.db.database import init_database
from app.services.email_service import run_due_email_schedules

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("koraiq.scheduler")

INTERVAL_SECONDS = 900  # Vérification toutes les 15 minutes


def main() -> None:
    settings = get_settings()
    settings.validate_production_security()
    db_url = normalize_database_url(settings.database_url)
    init_database(db_url)
    logger.info("Planificateur e-mail KoraIQ démarré (intervalle : %ss).", INTERVAL_SECONDS)

    while True:
        try:
            sent = run_due_email_schedules(db_url, settings=settings)
            if sent:
                logger.info("%d rapport(s) e-mail planifié(s) exécuté(s).", len(sent))
        except Exception:
            logger.exception("Erreur lors du cycle d'envoi planifié.")
        time.sleep(INTERVAL_SECONDS)


if __name__ == "__main__":
    main()
