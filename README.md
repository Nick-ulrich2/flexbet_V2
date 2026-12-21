# KoraIQ — Plateforme Multi-Marques Anti-Churn & CRM IA

Plateforme décisionnelle bilingue (**Français / Anglais**) conçue pour analyser le risque de décrochage des joueurs, générer des plans d’action et SMS marketing assistés par IA, exploiter les matchs et cotes légales en direct, et automatiser l’envoi de rapports PDF / Excel par e-mail pour chaque enseigne du groupe (*Plateforme Bet 1*, etc.), sur un noyau unique isolé par `tenant_id`.

---

## Architecture générale

- **Backend (`app/`)** : API FastAPI, base **SQLAlchemy Core** (SQLite en local, PostgreSQL / Supabase en production), authentification JWT multi-marques (`group_admin` et `brand_manager`, option « Se souvenir de moi », révocation de jeton et protection anti brute-force).
- **Moteur ML Anti-Churn (`app/ml/`)** : benchmark automatique (`RandomForest`, `HistGradientBoosting`, `LogisticRegression`), segmentation par profils joueurs, exclusion stricte des joueurs **Jeu Responsable (RG)** des actions marketing, et démonstrateur temporel à horizon 21 jours (`player_events`).
- **Flux sportif légal (`app/collector/`)** : synchronisation officielle via **The Odds API** (compétitions actives, matchs à venir et en direct, scores et estimation du temps écoulé, cotes `1 / X / 2`).
- **IA Stratège & Exports (`app/ai/`, `app/services/strategy_service.py`)** : rédaction structurée via **Google Gemini**, aperçu SMS mobile éditable, plans d’action **bilingues FR / EN**, export **PDF** (ReportLab) et **Excel** (.xlsx avec protection anti-injection de formules).
- **Rapports e-mail automatiques (`app/services/email_service.py`)** : planification quotidienne / hebdomadaire / mensuelle en tâche de fond avec pièces jointes PDF + Excel (envoi SMTP réel ou repli local `.eml`).
- **Frontend (`frontend/`)** : **Next.js 16** (App Router, Tailwind CSS v4, polices *Inter* et *Plus Jakarta Sans*, sélecteur de langue global `FR / EN`) :
  - `/login` : sélection de la plateforme puis authentification ;
  - `/dashboard` : indicateurs clés, import CSV joueurs, ré-entraînement ML et listes filtrables + export CSV ;
  - `/matches` : matchs et cotes en direct via The Odds API ;
  - `/campaigns` : espace SMS (aperçu mobile), plans d’action en 3 onglets, mode **En direct** et génération FR/EN ;
  - `/emails` : planification et déclenchement manuel des envois e-mail ;
  - `/platforms` *(Administrateur Groupe)* : gestion et création guidée de nouvelles plateformes (manager, CSV initial, alerte e-mail et synchro matchs).

---

## Architecture modulaire & Scalabilité

Le code a été découpé en modules courts, lisibles et commentés en français pour faciliter la maintenance humaine et la montée en charge multi-workers :

| Couche | Modules | Rôle |
| :--- | :--- | :--- |
| **Moteur ML (`app/ml/`)** | `preprocessing.py`, `segmentation.py`, `models.py`, `explainability.py`, `churn_engine.py` | Nettoyage & anti-fuite, segmentation K-Means, benchmark des modèles, explications métier et orchestration en 5 étapes |
| **Routes API (`app/routers/`)** | `deps.py`, `tenants.py`, `auth.py`, `market.py`, `churn.py`, `campaigns.py`, `emails.py` | Découpage propre des endpoints FastAPI autour d'un `app/main.py` allégé |
| **Cache & Anti-brute-force (`app/core/`)** | `state_backend.py` (`SharedCache`, `DistributedRateLimiter`) | Cache mémoire en local, bascule automatique sur **Redis** dès que `REDIS_URL` est défini |
| **Composants UI (`frontend/src/components/`)** | `dashboard/` (`DashboardKpiCards`, `PlayersListTable`), `campaigns/` (`CampaignSmsPanel`, `CampaignActionPlanTabs`, `NewCampaignForm`) | Pages Next.js courtes et réutilisables |
| **Scripts de production (`scripts/`)** | `run_scheduler.py`, `migrate_sqlite_to_postgres.py` | Planificateur d’e-mails autonome (pour déploiement multi-workers) et migration SQLite → PostgreSQL |

---

## Configuration (`.env`)

Variables utilisées par le backend (ne jamais commiter de clés secrètes dans Git) :

| Variable | Rôle |
| :--- | :--- |
| `APP_ENV` | `development` (local) ou `production` |
| `DATABASE_URL` | Chaîne SQLAlchemy (`sqlite:///data/betting_v2.db` ou `postgresql+psycopg://...`) |
| `SECRET_KEY` | Clé secrète JWT (min. 32 caractères sécurisés en production) |
| `TOKEN_TTL_MINUTES` / `REMEMBER_ME_TTL_MINUTES` | Durée de validité de session standard / prolongée |
| `ODDS_API_KEY` | Clé légale **The Odds API** pour les matchs, scores et cotes |
| `GEMINI_API_KEY` | Clé **Google Gemini** pour la génération des campagnes IA |
| `GEMINI_DEV_MODEL` / `GEMINI_PROD_MODELS` | Modèles Gemini utilisés en local et en secours |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | Paramètres SMTP pour l’envoi réel d’e-mails (sinon aperçu `.eml` local) |
| `CORS_ORIGINS` | Origines autorisées pour le frontend |

---

## Commandes rapides (Windows PowerShell)

### 1. Backend (API FastAPI)

```powershell
# Initialiser et vérifier la base de données locale
.\.venv\Scripts\python.exe scripts\manage_db.py --init --status

# Lancer tous les tests unitaires automatisés
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# Démarrer le serveur API (port 8000)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

### 2. Frontend (Next.js)

```powershell
$env:PATH = "C:\Program Files\nodejs;" + $env:PATH
Set-Location frontend

# Vérification qualité (ESLint + build TypeScript/Next.js)
npm.cmd run lint; if ($LASTEXITCODE -eq 0) { npm.cmd run build }

# Démarrer l'interface web (port 3000)
npm.cmd run dev
```

Une fois démarrés :
- Interface web : `http://localhost:3000`
- Santé API & doc interactive : `http://127.0.0.1:8000/health` · `http://127.0.0.1:8000/docs`
