-- Migration 004 : Marque blanche (Plateforme Bet 1 / Bet 2), flags e-mail exacts et révocation JWT

ALTER TABLE email_schedules ADD COLUMN include_excel INTEGER NOT NULL DEFAULT 1;

CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti TEXT PRIMARY KEY,
    revoked_at_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at_epoch INTEGER NOT NULL
);

UPDATE tenants
SET slug = 'plateforme-bet-1',
    name = 'Plateforme Bet 1',
    domain = 'bet-platform-1.local',
    logo_path = 'assets/brands/primebet_flexbet.png'
WHERE id = 'ten_primebet_zw';

UPDATE tenants
SET slug = 'plateforme-bet-2',
    name = 'Plateforme Bet 2',
    domain = 'bet-platform-2.local',
    logo_path = 'assets/brands/wandabet_placeholder.png'
WHERE id = 'ten_wandabet';

UPDATE users
SET email = 'admin@bet-group.local',
    full_name = 'Admin Groupe'
WHERE id = 'usr_group_admin';

UPDATE users
SET email = 'manager@bet-platform-1.local',
    full_name = 'Manager Plateforme Bet 1'
WHERE id = 'usr_primebet_mgr';

UPDATE users
SET email = 'manager@bet-platform-2.local',
    full_name = 'Manager Plateforme Bet 2'
WHERE id = 'usr_wandabet_mgr';
