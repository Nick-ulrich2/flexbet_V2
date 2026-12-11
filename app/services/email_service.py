"""Service d'envoi et de planification des e-mails marketing par marque (SMTP + repli .eml)."""

from __future__ import annotations

import json
import smtplib
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from app.ai.schemas import EmailScheduleCreate
from app.core.config import PROJECT_ROOT, Settings, get_settings
from app.db.database import get_connection
from app.services.collector_service import CollectorError

EXPORTS_DIR = PROJECT_ROOT / "data" / "exports"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_tenant(conn, tenant_slug: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM tenants WHERE slug = ? AND is_active = 1",
        (tenant_slug.strip().lower(),),
    ).fetchone()
    if row is None:
        raise CollectorError(f"Plateforme introuvable : {tenant_slug}", status_code=404)
    return dict(row)


def list_email_schedules(db_target: str | Path, tenant_slug: str) -> dict[str, Any]:
    """Liste les planifications d'envoi email configurées pour une marque."""
    with get_connection(db_target) as conn:
        tenant = _resolve_tenant(conn, tenant_slug)
        rows = conn.execute(
            """
            SELECT id, recipient_email, frequency, include_pdf, include_sms,
                   is_active, last_sent_at_utc, created_at_utc
            FROM email_schedules
            WHERE tenant_id = ?
            ORDER BY created_at_utc DESC
            """,
            (tenant["id"],),
        ).fetchall()

    return {
        "tenant_slug": tenant["slug"],
        "schedules": [
            {
                "schedule_id": r["id"],
                "recipient_email": r["recipient_email"],
                "frequency": r["frequency"],
                "include_pdf": bool(r["include_pdf"]),
                "include_excel": bool(r["include_sms"]),
                "is_active": bool(r["is_active"]),
                "last_sent_at_utc": r["last_sent_at_utc"],
                "created_at_utc": r["created_at_utc"],
            }
            for r in rows
        ],
    }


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
        conn.execute(
            """
            INSERT INTO email_schedules (
                id, tenant_id, recipient_email, frequency, include_pdf,
                include_sms, is_active, created_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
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


def send_tenant_campaign_email(
    db_target: str | Path,
    tenant_slug: str,
    recipient_email: str | None = None,
    campaign_id: str | None = None,
    settings: Settings | None = None,
    exports_root: Path | None = None,
) -> dict[str, Any]:
    """Construit et envoie (ou archive en .eml si SMTP absent) le rapport PDF + Excel."""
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

        target_recipient = (recipient_email or "").strip().lower()
        sched_row = None
        if not target_recipient:
            sched_row = conn.execute(
                """
                SELECT * FROM email_schedules
                WHERE tenant_id = ? AND is_active = 1
                ORDER BY created_at_utc DESC LIMIT 1
                """,
                (tid,),
            ).fetchone()
            if sched_row is None:
                raise CollectorError(
                    "Aucun destinataire précisé ni planification active pour cette marque.",
                    status_code=400,
                )
            target_recipient = sched_row["recipient_email"]

    blob = json.loads(cmp_row["brief_json"] or "{}")
    brief = blob.get("brief", {})
    kpi_meta = blob.get("kpi_meta", {})
    currency = str(tenant.get("currency") or "USD")
    ggr_risk = float(kpi_meta.get("monthly_ggr_at_risk_usd") or 0.0)
    top_drivers = ", ".join(kpi_meta.get("top_drivers", [])[:3]) or "Inactivité, Satisfaction, Échecs paiement"
    eligible_critical = int(brief.get("eligible_critical_players", 0))
    excluded_rg = int(brief.get("responsible_gambling_excluded_count", 0))

    msg = EmailMessage()
    msg["Subject"] = f"[{tenant['name']}] Plan de Rétention & Cibles — {cmp_row['target_segment']}"
    msg["From"] = cfg.smtp_from or cfg.smtp_user or f"crm-ai@{tenant['domain']}"
    msg["To"] = target_recipient

    body_lines = [
        f"Plateforme : {tenant['name']} ({tenant['domain']})",
        f"Segment ciblé : {cmp_row['target_segment']}",
        "",
        "Synthèse chiffrée :",
        f"- Cibles critiques éligibles : {eligible_critical} joueurs ({excluded_rg} exclus Jeu Responsable)",
        f"- GGR mensuel estimé à risque : {ggr_risk:,.2f} {currency}",
        f"- Top 3 raisons détectées : {top_drivers}",
        "",
        "SMS standard adaptable prêt pour envoi :",
        f"{cmp_row['sms_text']}",
        "",
        "Pièces jointes : Cahier des charges PDF + Fichier Excel (.xlsx) des joueurs ciblables.",
    ]
    msg.set_content("\n".join(body_lines))

    attached_files: list[str] = []
    pdf_path = Path(str(cmp_row["pdf_path"] or ""))
    if pdf_path.exists():
        msg.add_attachment(
            pdf_path.read_bytes(),
            maintype="application",
            subtype="pdf",
            filename=pdf_path.name,
        )
        attached_files.append(pdf_path.name)

    excel_path = Path(str(blob.get("excel_path") or ""))
    if excel_path.exists():
        msg.add_attachment(
            excel_path.read_bytes(),
            maintype="application",
            subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=excel_path.name,
        )
        attached_files.append(excel_path.name)

    sent_at = _utc_now_iso()
    smtp_ready = bool(cfg.smtp_host and cfg.smtp_user and cfg.smtp_password)
    delivery_status: str
    eml_archive_path = ""

    if smtp_ready:
        with smtplib.SMTP(cfg.smtp_host, cfg.smtp_port, timeout=15) as server:
            server.starttls()
            server.login(cfg.smtp_user, cfg.smtp_password)
            server.send_message(msg)
        delivery_status = "sent_smtp"
    else:
        mail_dir = (exports_root or EXPORTS_DIR) / clean_slug / "emails"
        mail_dir.mkdir(parents=True, exist_ok=True)
        eml_file = mail_dir / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{cmp_row['id']}.eml"
        eml_file.write_bytes(msg.as_bytes())
        eml_archive_path = str(eml_file)
        delivery_status = "dry_run_eml"

    if sched_row is not None:
        with get_connection(db_target) as conn:
            conn.execute(
                "UPDATE email_schedules SET last_sent_at_utc = ? WHERE id = ?",
                (sent_at, sched_row["id"]),
            )
            conn.commit()

    return {
        "tenant_slug": clean_slug,
        "brand_name": tenant["name"],
        "campaign_id": cmp_row["id"],
        "recipient_email": target_recipient,
        "status": delivery_status,
        "attachments": attached_files,
        "eml_path": eml_archive_path,
        "sent_at_utc": sent_at,
    }
