# Betting AI Analytics V2 — Socle Multi-Plateformes

Plateforme générique d'intelligence décisionnelle, anti-churn temporel et automatisation marketing conçue pour gérer plusieurs enseignes (*Primebet*, *Wandabet*, etc.) sur un noyau unique isolé par `tenant_id`.

## Structure (Jour 1 — Socle BDD & API Core)
- `migrations/001_init_multi_tenant.sql` : Schéma SQL multi-marques (compatible SQLite dev & PostgreSQL prod).
- `app/db/database.py` : Connexion, exécution idempotente des migrations et seed initial (`primebet`, `wandabet`).
- `app/schemas/tenant.py` : Validation Pydantic (`TenantCreate`, `TenantOut`).
- `app/main.py` : Serveur ASGI (`/health`, `/api/v1/tenants`, `/api/v1/tenants/{slug}`).
- `scripts/manage_db.py` : Outil en ligne de commande pour initialiser et inspecter la base.
- `docker-compose.yml` & `Dockerfile` : Déploiement PostgreSQL 16 + Redis 7 + API.

## Commandes rapides (Windows PowerShell)

```powershell
# 1. Initialiser et vérifier la base de données locale
.\.venv\Scripts\python.exe scripts\manage_db.py --init --status

# 2. Lancer les tests automatisés
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 3. Démarrer le serveur API en local
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Endpoints locaux une fois démarré :
- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/api/v1/tenants`
- `http://127.0.0.1:8000/api/v1/tenants/primebet`
