"""Service d'envoi et de planification des e-mails marketing par marque (SMTP + repli .eml).

CONTEXTE DANS LE PROJET :
- Qui appelle ce fichier ? `app/routers/emails.py` (page `/emails`), `app/main.py`
  (boucle toutes les 15 min) et `scripts/run_scheduler.py` (mode multi-workers).
- Ce qu'il lit / écrit : tables SQL `email_schedules` + `campaigns`, pièces jointes
  PDF / Excel dans `data/exports/`, et envoi via SMTP (ou archive `.eml` si SMTP vide).
- En cas de doublon ou d'échec, chaque destinataire est isolé et commité individuellement.
"""

from __future__ import annotations

import json
import logging
import smtplib
import ssl
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from app.ai.pdf_exporter import format_driver_labels
from app.ai.schemas import EmailScheduleCreate
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.db.database import get_connection
from app.services.collector_service import CollectorError

logger = logging.getLogger(__name__)
EXPORTS_DIR = PROJECT_ROOT / "data" / "exports"

_FREQUENCY_HOURS = {
    "daily": 24.0,
    "weekly": 168.0,
    "monthly": 720.0,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


def _resolve_tenant(conn, tenant_slug: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
        (tenant_slug.strip().lower(),),
    ).fetchone()
    if row is None:
        raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)
    return dict(row)


def list_email_schedules(
    db_target: str | Path,
    tenant_slug: str,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Liste les planifications d'envoi email configurées pour une marque."""
    cfg = settings or get_settings()
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        rows = conn.execute(
            """
            SELECT id, recipient_email, frequency, include_pdf, include_excel,
                   is_active, last_sent_at_utc, created_at_utc
            FROM email_schedules
            WHERE tenant_id = ?
            ORDER BY created_at_utc DESC
            """,
            (tenant["id"],),
        ).fetchall()

    return {
        "tenant_slug": tenant["slug"],
        "smtp_configured": bool(cfg.smtp_host and cfg.smtp_user and cfg.smtp_password),
        "schedules": [
            {
                "schedule_id": r["id"],
                "recipient_email": r["recipient_email"],
                "frequency": r["frequency"],
                "include_pdf": bool(r["include_pdf"]),
                "include_excel": bool(r["include_excel"]),
                "is_active": bool(r["is_active"]),
                "last_sent_at_utc": r["last_sent_at_utc"],
                "created_at_utc": r["created_at_utc"],
            }
            for r in rows
        ],
    }


def delete_email_schedule(
    db_target: str | Path,
    tenant_slug: str,
    schedule_id: str,
) -> dict[str, Any]:
    """Supprime une planification e-mail appartenant à la marque active."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        row = conn.execute(
            "SELECT id FROM email_schedules WHERE id = ? AND tenant_id = ?",
            (schedule_id, tenant["id"]),
        ).fetchone()
        if row is None:
            raise CollectorError(f"Planification introuvable : {schedule_id}", status_code=404)
        conn.execute(
            "DELETE FROM email_schedules WHERE id = ? AND tenant_id = ?",
            (schedule_id, tenant["id"]),
        )
        conn.commit()
    return {"status": "deleted", "schedule_id": schedule_id, "tenant_slug": tenant["slug"]}


def create_email_schedule(
    db_target: str | Path,
    tenant_slug: str,
    req: EmailScheduleCreate,
) -> dict[str, Any]:
    """Enregistre une nouvelle planification email quotidienne, hebdo ou mensuelle."""
    clean_email = req.recipient_email.strip().lower()
    if "@" not in clean_email or "." not in clean_email.split("@")[-1]:
        raise CollectorError("Adresse e-mail destinataire invalide.", status_code=422)

    schedule_id = f"eml_{uuid.uuid4().hex[:12]}"
    now_utc = _utc_now_iso()
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        dup = conn.execute(
            """
            SELECT id FROM email_schedules
            WHERE tenant_id = ? AND LOWER(recipient_email) = ? AND is_active = 1
            """,
            (tenant["id"], clean_email),
        ).fetchone()
        if dup is not None:
            raise CollectorError(
                "Cette adresse e-mail est déjà enregistrée pour cette plateforme.",
                status_code=409,
            )
        conn.execute(
            """
            INSERT INTO email_schedules (
                id, tenant_id, recipient_email, frequency, include_pdf,
                include_sms, include_excel, is_active, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, 1, ?, 1, ?)
            """,
            (
                schedule_id,
                tenant["id"],
                clean_email,
                req.frequency,
                1 if req.include_pdf else 0,
                1 if req.include_excel else 0,
                now_utc,
            ),
        )
        conn.commit()

    return {
        "schedule_id": schedule_id,
        "tenant_slug": tenant["slug"],
        "recipient_email": clean_email,
        "frequency": req.frequency,
        "include_pdf": req.include_pdf,
        "include_excel": req.include_excel,
        "is_active": True,
        "created_at_utc": now_utc,
    }


def _send_via_smtp(msg: EmailMessage, cfg: Settings) -> None:
    """Envoie un e-mail via SMTP_SSL (port 465) ou STARTTLS (ex. 587) avec bascule auto 587 → 465."""
    ssl_context = ssl.create_default_context()
    ports_tried: list[int] = []

    if cfg.smtp_port == 465:
        ports_tried.append(465)
        try:
            with smtplib.SMTP_SSL(cfg.smtp_host, 465, timeout=15, context=ssl_context) as server:
                server.login(cfg.smtp_user, cfg.smtp_password)
                server.send_message(msg)
            return
        except (OSError, smtplib.SMTPException) as exc:
            raise CollectorError(
                f"Échec de l'envoi SMTP SSL ({cfg.smtp_host}:465) : {exc}. "
                "Vérifiez votre connexion Internet, votre pare-feu ou votre mot de passe d'application.",
                status_code=502,
            ) from exc

    ports_tried.append(cfg.smtp_port)
    try:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as server:
            server.starttls(context=ssl_context)
            server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)
        return
    except smtplib.SMTPException as exc:
        raise CollectorError(
            f"Échec de l'envoi SMTP ({cfg.smtp_host}:{cfg.smtp_port}) : {exc}",
            status_code=502,
        ) from exc
    except OSError as exc:
        if cfg.smtp_port != 587:
            raise CollectorError(
                f"Échec de l'envoi SMTP ({cfg.smtp_host}:{cfg.smtp_port}) : {exc}. "
                "Vérifiez votre connexion réseau ou pare-feu.",
                status_code=502,
            ) from exc
        logger.info(
            "Connexion SMTP %s:587 impossible (%s) — nouvelle tentative automatique sur le port 465 (SSL).",
            cfg.smtp_host,
            exc,
        )
        ports_tried.append(465)
        try:
            with smtplib.SMTP_SSL(cfg.smtp_host, 465, timeout=15, context=ssl_context) as server:
                server.login(cfg.smtp_user, cfg.smtp_password)
                server.send_message(msg)
            return
        except (OSError, smtplib.SMTPException) as fallback_exc:
            tried_label = " et ".join(str(p) for p in ports_tried)
            raise CollectorError(
                f"Échec de l'envoi SMTP ({cfg.smtp_host}, ports testés : {tried_label}) : {fallback_exc}. "
                "Le réseau/FAI ou le pare-feu bloque probablement les ports SMTP sortants.",
                status_code=502,
            ) from fallback_exc


def _deliver_single_recipient(
    tenant: dict[str, Any],
    cmp_row: dict[str, Any],
    recipient_email: str,
    include_pdf: bool,
    include_excel: bool,
    cfg: Settings,
    exports_root: Path | None = None,
) -> dict[str, Any]:
    blob = json.loads(cmp_row["brief_json"] or "{}")
    brief = blob.get("brief", {})
    kpi_meta = blob.get("kpi_meta", {})
    top_drivers = format_driver_labels(kpi_meta.get("top_drivers"))
    eligible_critical = int(brief.get("eligible_critical_players", 0))
    excluded_rg = int(brief.get("responsible_gambling_excluded_count", 0))
    domain = str(tenant.get("domain") or "").strip()
    is_local_domain = not domain or domain.endswith(".local")
    platform_line = tenant["name"] if is_local_domain else f"{tenant['name']} ({domain})"

    msg = EmailMessage()
    msg["Subject"] = f"[{tenant['name']}] Plan de Rétention & Cibles — {cmp_row['target_segment']}"
    msg["From"] = cfg.smtp_from or cfg.smtp_user or f"crm-{tenant['slug']}@kora.ai"
    msg["To"] = recipient_email

    poster_raw = str(cmp_row.get("banner_image_path") or blob.get("poster_path") or "")
    poster_path = Path(poster_raw) if poster_raw else None
    has_poster = bool(poster_path and poster_path.is_file())

    body_lines = [
        f"Plateforme : {platform_line}",
        f"Segment ciblé : {cmp_row['target_segment']}",
        "",
        "Synthèse :",
        f"- Joueurs ciblés à contacter : {eligible_critical} ({excluded_rg} exclus Jeu Responsable)",
        f"- Top 3 facteurs de départ : {top_drivers}",
        "",
        "SMS prêt pour envoi :",
        f"{cmp_row['sms_text']}",
    ]
    if has_poster:
        body_lines.append("")
        body_lines.append("Affiche visuelle de la campagne incluse en pièce jointe (PNG).")
    msg.set_content("\n".join(body_lines))

    attached_files: list[str] = []
    if include_pdf:
        pdf_path = Path(str(cmp_row.get("pdf_path") or ""))
        if pdf_path.exists():
            msg.add_attachment(
                pdf_path.read_bytes(),
                maintype="application",
                subtype="pdf",
                filename=pdf_path.name,
            )
            attached_files.append(pdf_path.name)

    if include_excel:
        excel_path = Path(str(blob.get("excel_path") or ""))
        if excel_path.exists():
            msg.add_attachment(
                excel_path.read_bytes(),
                maintype="application",
                subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                filename=excel_path.name,
            )
            attached_files.append(excel_path.name)

    if has_poster and poster_path is not None:
        msg.add_attachment(
            poster_path.read_bytes(),
            maintype="image",
            subtype="png",
            filename=poster_path.name,
        )
        attached_files.append(poster_path.name)

    sent_at = _utc_now_iso()
    smtp_ready = bool(cfg.smtp_host and cfg.smtp_user and cfg.smtp_password)
    eml_archive_path = ""

    if smtp_ready:
        _send_via_smtp(msg, cfg)
        delivery_status = "sent_smtp"
    else:
        mail_dir = (exports_root or EXPORTS_DIR) / tenant["slug"] / "emails"
        mail_dir.mkdir(parents=True, exist_ok=True)
        eml_file = mail_dir / f"{_utc_now().strftime('%Y%m%dT%H%M%SZ')}_{cmp_row['id']}_{uuid.uuid4().hex[:6]}.eml"
        eml_file.write_bytes(msg.as_bytes())
        eml_archive_path = str(eml_file)
        delivery_status = "dry_run_eml"

    return {
        "recipient_email": recipient_email,
        "status": delivery_status,
        "mode": delivery_status,
        "include_pdf": include_pdf,
        "include_excel": include_excel,
        "attachments": attached_files,
        "eml_path": eml_archive_path,
        "eml_filename": Path(eml_archive_path).name if eml_archive_path else "",
        "sent_at_utc": sent_at,
    }


def send_tenant_campaign_email(
    db_target: str | Path,
    tenant_slug: str,
    recipient_email: str | None = None,
    campaign_id: str | None = None,
    settings: Settings | None = None,
    exports_root: Path | None = None,
    only_schedule_id: str | None = None,
) -> dict[str, Any]:
    """Envoie la campagne à tous les destinataires actifs en respectant PDF/Excel."""
    cfg = settings or get_settings()
    clean_slug = tenant_slug.strip().lower()

    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, clean_slug)
        tid = tenant["id"]

        if campaign_id:
            cmp_row = conn.execute(
                "SELECT * FROM campaigns WHERE id = ? AND tenant_id = ?",
                (campaign_id, tid),
            ).fetchone()
        else:
            cmp_row = conn.execute(
                "SELECT * FROM campaigns WHERE tenant_id = ? ORDER BY created_at_utc DESC LIMIT 1",
                (tid,),
            ).fetchone()

        if cmp_row is None:
            raise CollectorError(
                f"Aucune campagne générée pour '{clean_slug}'. Générez d'abord un brief.",
                status_code=404,
            )

        targets: list[dict[str, Any]] = []
        if recipient_email and recipient_email.strip():
            clean_rec = recipient_email.strip().lower()
            if "@" not in clean_rec or "." not in clean_rec.split("@")[-1]:
                raise CollectorError("Adresse e-mail de test invalide.", status_code=422)
            targets.append(
                {
                    "schedule_id": None,
                    "recipient_email": clean_rec,
                    "include_pdf": True,
                    "include_excel": True,
                }
            )
        else:
            if only_schedule_id:
                sched_rows = conn.execute(
                    "SELECT * FROM email_schedules WHERE id = ? AND tenant_id = ? AND is_active = 1",
                    (only_schedule_id, tid),
                ).fetchall()
            else:
                sched_rows = conn.execute(
                    "SELECT * FROM email_schedules WHERE tenant_id = ? AND is_active = 1 ORDER BY created_at_utc DESC",
                    (tid,),
                ).fetchall()
            if not sched_rows:
                raise CollectorError(
                    "Aucun destinataire précisé ni planification active pour cette marque.",
                    status_code=400,
                )
            for s in sched_rows:
                targets.append(
                    {
                        "schedule_id": s["id"],
                        "recipient_email": s["recipient_email"],
                        "include_pdf": bool(s["include_pdf"]),
                        "include_excel": bool(s["include_excel"]),
                    }
                )

    cmp_dict = dict(cmp_row)
    deliveries: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    with get_connection(db_target) as conn:
        for t in targets:
            try:
                res = _deliver_single_recipient(
                    tenant=tenant,
                    cmp_row=cmp_dict,
                    recipient_email=t["recipient_email"],
                    include_pdf=t["include_pdf"],
                    include_excel=t["include_excel"],
                    cfg=cfg,
                    exports_root=exports_root,
                )
            except Exception as exc:
                logger.warning(
                    "Échec d'envoi e-mail (%s → %s) : %s",
                    clean_slug,
                    t["recipient_email"],
                    exc,
                )
                errors.append({"recipient_email": t["recipient_email"], "error": str(exc)})
                continue
            deliveries.append(res)
            if t["schedule_id"] is not None:
                conn.execute(
                    "UPDATE email_schedules SET last_sent_at_utc = ? WHERE id = ?",
                    (res["sent_at_utc"], t["schedule_id"]),
                )
                # Commit individuel : un échec sur le destinataire suivant ne provoquera pas de doublon.
                conn.commit()

    if not deliveries:
        raise CollectorError(
            f"Échec d'envoi pour tous les destinataires ({len(errors)}).",
            status_code=502,
        )

    first = deliveries[0]
    return {
        "tenant_slug": clean_slug,
        "brand_name": tenant["name"],
        "campaign_id": cmp_dict["id"],
        "sent_count": len(deliveries),
        "failed_count": len(errors),
        "errors": errors,
        "deliveries": deliveries,
        "recipient_email": first["recipient_email"],
        "status": first["status"],
        "mode": first["status"],
        "attachments": first["attachments"],
        "eml_path": first["eml_path"],
        "eml_filename": first["eml_filename"],
        "sent_at_utc": first["sent_at_utc"],
    }


def get_email_eml_path(
    db_target: str | Path,
    tenant_slug: str,
    filename: str,
    exports_root: Path | None = None,
) -> Path:
    """Résout de façon sécurisée le chemin d'un aperçu .eml généré pour une marque."""
    clean_slug = tenant_slug.strip().lower()
    safe_name = Path(filename or "").name
    if not safe_name or not safe_name.endswith(".eml") or safe_name != filename:
        raise CollectorError("Nom de fichier d'aperçu e-mail invalide.", status_code=400)

    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, clean_slug)

    eml_path = (exports_root or EXPORTS_DIR) / tenant["slug"] / "emails" / safe_name
    if not eml_path.is_file():
        raise CollectorError("Aperçu e-mail (.eml) introuvable.", status_code=404)
    return eml_path


def _is_schedule_due(last_sent_raw: str | None, frequency: str, now_utc: datetime) -> bool:
    if not last_sent_raw:
        return True
    try:
        last_dt = datetime.fromisoformat(last_sent_raw.replace("Z", "+00:00"))
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return True
    required_hours = _FREQUENCY_HOURS.get(frequency, 168.0)
    elapsed_hours = (now_utc - last_dt).total_seconds() / 3600.0
    return elapsed_hours >= required_hours


def run_due_email_schedules(
    db_target: str | Path,
    settings: Settings | None = None,
    exports_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Exécute automatiquement toutes les planifications arrivées à échéance."""
    cfg = settings or get_settings()
    now_utc = _utc_now()
    with get_connection(db_target) as conn:
        rows = conn.execute(
            """
            SELECT s.id AS schedule_id, s.frequency, s.last_sent_at_utc, t.slug AS tenant_slug
            FROM email_schedules s
            JOIN tenants t ON t.id = s.tenant_id
            WHERE s.is_active = 1 AND t.is_active = 1
            """
        ).fetchall()

    dispatched: list[dict[str, Any]] = []
    for row in rows:
        if not _is_schedule_due(row["last_sent_at_utc"], row["frequency"], now_utc):
            continue
        try:
            res = send_tenant_campaign_email(
                db_target=db_target,
                tenant_slug=row["tenant_slug"],
                settings=cfg,
                exports_root=exports_root,
                only_schedule_id=row["schedule_id"],
            )
            dispatched.append(res)
        except CollectorError as exc:
            logger.info("Envoi planifié différé (%s) : %s", row["tenant_slug"], exc.detail)
        except (OSError, smtplib.SMTPException) as exc:
            logger.warning("Échec envoi planifié (%s) : %s", row["tenant_slug"], exc)
    return dispatched
