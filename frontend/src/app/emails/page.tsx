"use client";

/**
 * CONTEXTE DE LA PAGE `/emails` (Rapports automatiques par e-mail) :
 * - Ce que fait le manager : inscrit les destinataires qui doivent recevoir les PDF
 *   et Excel (quotidien / hebdomadaire / mensuel), ou lance un envoi immédiat.
 * - Routes backend appelées :
 *   - `GET/POST/DELETE /workspace/{slug}/email-schedules`
 *   - `POST /workspace/{slug}/email-schedules/send-now`
 *   - `GET /workspace/{slug}/email-schedules/eml/{filename}` (aperçu local si SMTP vide).
 * - Si les mails partent en mode `.eml` local, renseigner les variables `SMTP_*` dans `.env`.
 */

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  Mail,
  Plus,
  Send,
  Trash2,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  createEmailSchedule,
  deleteEmailSchedule,
  downloadEmailPreviewEml,
  fetchCampaigns,
  fetchEmailSchedules,
  sendCampaignEmailNow,
} from "@/lib/api";
import { useLanguage } from "@/lib/i18n";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type { CampaignItem, EmailScheduleItem } from "@/lib/types";

interface EmailsCachePayload {
  schedules: EmailScheduleItem[];
  smtpConfigured: boolean;
  campaigns: CampaignItem[];
}

export default function EmailsPage() {
  const router = useRouter();
  const { locale, t } = useLanguage();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [schedules, setSchedules] = useState<EmailScheduleItem[]>([]);
  const [smtpConfigured, setSmtpConfigured] = useState<boolean>(false);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);

  const [recipientEmail, setRecipientEmail] = useState<string>("");
  const [frequency, setFrequency] = useState<"daily" | "weekly" | "monthly">(
    "weekly"
  );
  const [includePdf, setIncludePdf] = useState<boolean>(true);
  const [includeExcel, setIncludeExcel] = useState<boolean>(true);

  const [testEmail, setTestEmail] = useState<string>("");
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>("");

  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [sendingNow, setSendingNow] = useState<boolean>(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [lastEmlFilename, setLastEmlFilename] = useState<string>("");
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const frequencyLabels: Record<EmailScheduleItem["frequency"], string> = {
    daily: t("Chaque jour", "Daily"),
    weekly: t("Chaque semaine", "Weekly"),
    monthly: t("Chaque mois", "Monthly"),
  };

  const formatDate = useCallback(
    (iso: string | null) => {
      if (!iso) return t("Jamais envoyé", "Never sent");
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return iso;
      return d.toLocaleString(locale, {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    },
    [locale, t]
  );

  const loadData = useCallback(
    async (activeSession: StoredSession) => {
      try {
        const [schedRes, cmpRes] = await Promise.all([
          fetchEmailSchedules(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
        ]);
        const nextSchedules = schedRes.schedules ?? [];
        const nextSmtp = Boolean(schedRes.smtp_configured);
        const cmpList = cmpRes.campaigns ?? [];
        setSession(activeSession);
        setSchedules(nextSchedules);
        setSmtpConfigured(nextSmtp);
        setCampaigns(cmpList);
        setCache<EmailsCachePayload>(`emails:${activeSession.tenant.slug}`, {
          schedules: nextSchedules,
          smtpConfigured: nextSmtp,
          campaigns: cmpList,
        });
        if (cmpList.length > 0) {
          setSelectedCampaignId((prev) =>
            prev && cmpList.some((c) => c.campaign_id === prev)
              ? prev
              : cmpList[0].campaign_id
          );
        }
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 || err.status === 403)
        ) {
          clearSession();
          router.replace("/login");
          return;
        }
        setSession(activeSession);
        setFeedback({
          type: "error",
          text:
            err instanceof ApiError
              ? err.message
              : "Impossible de charger les paramètres d'e-mail.",
        });
      } finally {
        setLoading(false);
      }
    },
    [router]
  );

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    let cancelled = false;
    async function init(activeSession: StoredSession) {
      await Promise.resolve();
      if (cancelled) return;
      const cacheKey = `emails:${activeSession.tenant.slug}`;
      const cached = getCache<EmailsCachePayload>(cacheKey);
      if (cached) {
        setSession(activeSession);
        setSchedules(cached.schedules);
        setSmtpConfigured(cached.smtpConfigured);
        setCampaigns(cached.campaigns);
        if (cached.campaigns.length > 0) {
          setSelectedCampaignId((prev) =>
            prev && cached.campaigns.some((c) => c.campaign_id === prev)
              ? prev
              : cached.campaigns[0].campaign_id
          );
        }
        setLoading(false);
      }

      try {
        const [schedRes, cmpRes] = await Promise.all([
          fetchEmailSchedules(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
        ]);
        if (cancelled) return;
        const nextSchedules = schedRes.schedules ?? [];
        const nextSmtp = Boolean(schedRes.smtp_configured);
        const cmpList = cmpRes.campaigns ?? [];
        setSession(activeSession);
        setSchedules(nextSchedules);
        setSmtpConfigured(nextSmtp);
        setCampaigns(cmpList);
        setCache<EmailsCachePayload>(cacheKey, {
          schedules: nextSchedules,
          smtpConfigured: nextSmtp,
          campaigns: cmpList,
        });
        if (cmpList.length > 0) {
          setSelectedCampaignId((prev) =>
            prev && cmpList.some((c) => c.campaign_id === prev)
              ? prev
              : cmpList[0].campaign_id
          );
        }
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 || err.status === 403)
        ) {
          clearSession();
          router.replace("/login");
          return;
        }
        if (!cancelled && !cached) {
          setSession(activeSession);
          setFeedback({
            type: "error",
            text:
              err instanceof ApiError
                ? err.message
                : "Impossible de charger les paramètres d'e-mail.",
          });
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void init(stored);
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function handleCreateSchedule(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !recipientEmail.trim()) {
      setFeedback({
        type: "error",
        text: t(
          "Entrez l'adresse e-mail du responsable.",
          "Enter the manager's email address."
        ),
      });
      return;
    }

    setSaving(true);
    setFeedback(null);
    try {
      const created = await createEmailSchedule(
        session.tenant.slug,
        session.token,
        {
          recipient_email: recipientEmail.trim(),
          frequency,
          include_pdf: includePdf,
          include_excel: includeExcel,
        }
      );
      invalidateCache(`emails:${session.tenant.slug}`);
      setSchedules((prev) => [created, ...prev]);
      setRecipientEmail("");
      setFeedback({
        type: "success",
        text: t(
          `Envoi automatique enregistré pour ${created.recipient_email} (${frequencyLabels[created.frequency]}).`,
          `Scheduled delivery saved for ${created.recipient_email} (${frequencyLabels[created.frequency]}).`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Impossible d'enregistrer cette planification.",
                "Unable to save this schedule."
              ),
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(scheduleId: string) {
    if (!session) return;
    setDeletingId(scheduleId);
    setFeedback(null);
    try {
      await deleteEmailSchedule(
        session.tenant.slug,
        session.token,
        scheduleId
      );
      invalidateCache(`emails:${session.tenant.slug}`);
      setSchedules((prev) =>
        prev.filter((item) => item.schedule_id !== scheduleId)
      );
      setFeedback({
        type: "success",
        text: t(
          "Destinataire retiré de la liste automatique.",
          "Recipient removed from automated schedule."
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Impossible de supprimer ce destinataire.",
                "Unable to remove this recipient."
              ),
      });
    } finally {
      setDeletingId(null);
    }
  }

  async function handleSendNow(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session) return;

    setSendingNow(true);
    setFeedback(null);
    setLastEmlFilename("");
    try {
      const res = await sendCampaignEmailNow(
        session.tenant.slug,
        session.token,
        {
          recipient_email: testEmail.trim() || undefined,
          campaign_id: selectedCampaignId || undefined,
        }
      );
      invalidateCache(`emails:${session.tenant.slug}`);
      await loadData(session);
      const effectiveMode = res.mode || res.status || "";
      const isDryRun = effectiveMode === "dry_run_eml" || !smtpConfigured;
      if (isDryRun && res.eml_filename) {
        setLastEmlFilename(res.eml_filename);
      }
      setFeedback({
        type: "success",
        text: isDryRun
          ? t(
              `Mode démo local : aucun e-mail réel envoyé. Aperçu prêt (${res.sent_count} destinataire(s)) avec PDF et Excel — configurez SMTP dans .env pour l'envoi réel.`,
              `Local demo mode: no real email sent. Preview ready (${res.sent_count} recipient(s)) with PDF and Excel — configure SMTP in .env for live delivery.`
            )
          : t(
              `E-mail envoyé avec succès à ${res.sent_count} destinataire(s).`,
              `Email sent successfully to ${res.sent_count} recipient(s).`
            ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Échec de l'envoi du rapport e-mail.",
                "Failed to send email report."
              ),
      });
    } finally {
      setSendingNow(false);
    }
  }

  async function handleDownloadEml() {
    if (!session || !lastEmlFilename) return;
    try {
      await downloadEmailPreviewEml(
        session.tenant.slug,
        session.token,
        lastEmlFilename
      );
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Impossible de télécharger l'aperçu (.eml).",
                "Unable to download preview (.eml)."
              ),
      });
    }
  }

  const canSendNow =
    campaigns.length > 0 && (schedules.length > 0 || testEmail.trim().length > 0);

  const previewCampaign = useMemo(
    () =>
      campaigns.find((c) => c.campaign_id === selectedCampaignId) ??
      campaigns[0] ??
      null,
    [campaigns, selectedCampaignId]
  );

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        {t("Chargement...", "Loading...")}
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="mb-7 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            {t("Rapports e-mail automatiques", "Automated Email Reports")}
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            {t(
              `Envoyez automatiquement le plan PDF et le fichier Excel des joueurs à vos responsables sur «${session.tenant.name}».`,
              `Automatically send the PDF brief and target Excel file to stakeholders on "${session.tenant.name}".`
            )}
          </p>
        </div>

        <span
          className={`inline-flex shrink-0 items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-medium ${
            smtpConfigured
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-amber-200 bg-amber-50 text-amber-900"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              smtpConfigured ? "bg-emerald-500" : "bg-amber-500"
            }`}
          />
          {smtpConfigured
            ? t("Serveur SMTP configuré", "SMTP server configured")
            : t("Mode démo local (.eml)", "Local demo mode (.eml)")}
        </span>
      </div>

      {feedback && (
        <div
          role="status"
          className={`mb-6 flex items-center justify-between gap-3 rounded-xl border px-4 py-3 text-xs sm:text-sm ${
            feedback.type === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : "border-[#B10036]/25 bg-[#B10036]/5 text-[#881337]"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {feedback.type === "success" ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#B10036]" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="text-xs font-medium text-[#4B5563] hover:text-[#121215]"
          >
            {t("Fermer", "Close")}
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Gauche */}
        <div className="space-y-6 xl:col-span-5">
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              {t("Ajouter un destinataire", "Add a recipient")}
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              {t(
                "Choisissez qui reçoit les rapports et à quel rythme.",
                "Choose who receives the reports and how often."
              )}
            </p>

            <form onSubmit={handleCreateSchedule} className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="sched-email"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Adresse e-mail du responsable", "Manager email address")}
                </label>
                <input
                  id="sched-email"
                  type="email"
                  required
                  value={recipientEmail}
                  onChange={(e) => setRecipientEmail(e.target.value)}
                  placeholder={t(
                    "responsable.marketing@entreprise.com",
                    "marketing.lead@company.com"
                  )}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div>
                <span className="mb-1.5 block text-xs font-semibold text-[#1F2937]">
                  {t("Fréquence d'envoi", "Delivery frequency")}
                </span>
                <div className="grid grid-cols-3 gap-2">
                  {(["daily", "weekly", "monthly"] as const).map((freq) => {
                    const active = frequency === freq;
                    return (
                      <button
                        key={freq}
                        type="button"
                        onClick={() => setFrequency(freq)}
                        className={`cursor-pointer rounded-xl border py-2 px-2 text-xs font-medium transition-colors ${
                          active
                            ? "border-[#121215] bg-[#121215] text-white"
                            : "border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                        }`}
                      >
                        {frequencyLabels[freq]}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2 pt-1">
                <span className="block text-xs font-semibold text-[#1F2937]">
                  {t("Pièces jointes incluses", "Included attachments")}
                </span>
                <label className="flex cursor-pointer items-center gap-2.5 text-xs text-[#374151]">
                  <input
                    type="checkbox"
                    checked={includePdf}
                    onChange={(e) => setIncludePdf(e.target.checked)}
                    className="h-4 w-4 accent-[#B10036]"
                  />
                  <span>
                    {t(
                      "Joindre le plan marketing (PDF)",
                      "Attach marketing brief (PDF)"
                    )}
                  </span>
                </label>
                <label className="flex cursor-pointer items-center gap-2.5 text-xs text-[#374151]">
                  <input
                    type="checkbox"
                    checked={includeExcel}
                    onChange={(e) => setIncludeExcel(e.target.checked)}
                    className="h-4 w-4 accent-[#B10036]"
                  />
                  <span>
                    {t(
                      "Joindre la liste des joueurs ciblés (Excel)",
                      "Attach target players list (Excel)"
                    )}
                  </span>
                </label>
              </div>

              <button
                type="submit"
                disabled={saving}
                className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:opacity-60"
              >
                {saving ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-4 w-4" />
                )}
                <span>
                  {t("Enregistrer la planification", "Save schedule")}
                </span>
              </button>
            </form>
          </section>

          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              {t("Envoyer un test maintenant", "Send a test now")}
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              {t(
                "Laissez l'e-mail vide pour envoyer à toute la liste programmée ci-contre.",
                "Leave the email blank to send to all scheduled recipients."
              )}
            </p>

            <form onSubmit={handleSendNow} className="mt-4 space-y-3.5">
              <div>
                <label
                  htmlFor="test-campaign"
                  className="mb-1 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Campagne à joindre", "Campaign to attach")}
                </label>
                <select
                  id="test-campaign"
                  value={selectedCampaignId}
                  onChange={(e) => setSelectedCampaignId(e.target.value)}
                  disabled={campaigns.length === 0}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs text-[#121215] focus:border-[#B10036] focus:outline-none"
                >
                  {campaigns.length === 0 ? (
                    <option value="">
                      {t(
                        "Aucune campagne générée (créez-en une d'abord)",
                        "No campaign created yet (create one first)"
                      )}
                    </option>
                  ) : (
                    campaigns.map((c) => (
                      <option key={c.campaign_id} value={c.campaign_id}>
                        {c.title}
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div>
                <label
                  htmlFor="test-email"
                  className="mb-1 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Adresse test (optionnel)", "Test address (optional)")}
                </label>
                <input
                  id="test-email"
                  type="email"
                  value={testEmail}
                  onChange={(e) => setTestEmail(e.target.value)}
                  placeholder={t("mon.mail@entreprise.com", "my.email@company.com")}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={sendingNow || !canSendNow}
                className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-[#B10036] bg-white px-4 py-2.5 text-xs sm:text-sm font-semibold text-[#B10036] transition-colors hover:bg-[#B10036]/5 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {sendingNow ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
                <span>{t("Envoyer maintenant", "Send now")}</span>
              </button>

              {!canSendNow && campaigns.length > 0 && (
                <p className="text-[11px] text-[#6B7280]">
                  {t(
                    "Ajoutez au moins un destinataire ci-dessus ou saisissez une adresse test.",
                    "Add at least one recipient above or enter a test address."
                  )}
                </p>
              )}

              {lastEmlFilename && (
                <button
                  type="button"
                  onClick={() => void handleDownloadEml()}
                  className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-[#D1D5DB] bg-[#F9FAFB] px-4 py-2 text-xs font-semibold text-[#121215] hover:bg-[#F3F4F6]"
                >
                  <Download className="h-3.5 w-3.5 text-[#B10036]" />
                  <span>
                    {t(
                      "Télécharger l'aperçu généré (.eml)",
                      "Download generated preview (.eml)"
                    )}
                  </span>
                </button>
              )}
            </form>
          </section>
        </div>

        {/* Droite */}
        <div className="space-y-6 xl:col-span-7">
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              {t("Destinataires programmés", "Scheduled recipients")} ({schedules.length})
            </h2>

            {loading ? (
              <div className="mt-4 space-y-2.5">
                <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
                <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
              </div>
            ) : schedules.length === 0 ? (
              <div className="mt-4 rounded-xl border border-dashed border-[#D1D5DB] bg-[#FCFBFA] p-6 text-center text-xs text-[#6B7280]">
                <Mail className="mx-auto h-6 w-6 text-[#9CA3AF]" />
                <p className="mt-2">
                  {t(
                    "Aucun destinataire enregistré pour cette plateforme.",
                    "No scheduled recipients for this platform."
                  )}
                </p>
              </div>
            ) : (
              <ul className="mt-4 divide-y divide-[#F3F4F6]">
                {schedules.map((item) => (
                  <li
                    key={item.schedule_id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3.5"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-[#121215]">
                        {item.recipient_email}
                      </p>
                      <p className="mt-0.5 text-xs text-[#6B7280]">
                        {frequencyLabels[item.frequency]} ·{" "}
                        {t("Dernier envoi :", "Last sent:")}{" "}
                        {formatDate(item.last_sent_at_utc)}
                      </p>
                    </div>

                    <div className="flex items-center gap-2">
                      {item.include_pdf && (
                        <span className="rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2 py-0.5 text-[11px] font-medium text-[#374151]">
                          PDF
                        </span>
                      )}
                      {item.include_excel && (
                        <span className="rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2 py-0.5 text-[11px] font-medium text-[#374151]">
                          Excel
                        </span>
                      )}
                      <button
                        type="button"
                        disabled={deletingId === item.schedule_id}
                        onClick={() => void handleDelete(item.schedule_id)}
                        aria-label={`${t("Supprimer", "Delete")} ${item.recipient_email}`}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#E5E7EB] px-2.5 py-1.5 text-xs font-medium text-[#B10036] hover:bg-[#B10036]/5 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>{t("Retirer", "Remove")}</span>
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              {t("Aperçu du mail reçu", "Email preview")}
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              {t(
                "Ce que recevront vos responsables dans leur boîte de réception",
                "What stakeholders will receive in their inbox"
              )}
            </p>

            <div className="mt-4 overflow-hidden rounded-xl border border-[#E5E7EB] bg-[#FCFBFA]">
              <div className="border-b border-[#E5E7EB] bg-white px-4 py-3 text-xs text-[#4B5563]">
                <span className="font-semibold text-[#121215]">
                  {t("Objet :", "Subject:")}
                </span>{" "}
                [{session.tenant.name}] {t("Plan de Rétention & Cibles", "Retention Brief & Targets")} —{" "}
                {previewCampaign?.target_segment ||
                  t("Joueurs prioritaires", "Priority players")}
              </div>
              <div className="border-t-2 border-[#B10036] p-5 text-xs sm:text-sm text-[#374151] space-y-3">
                <p className="font-semibold text-[#121215]">
                  {t("Plateforme :", "Platform:")}{" "}
                  {session.tenant.domain &&
                  !session.tenant.domain.endsWith(".local")
                    ? `${session.tenant.name} (${session.tenant.domain})`
                    : session.tenant.name}
                </p>
                {previewCampaign ? (
                  <>
                    <p>
                      {t("Joueurs ciblés à contacter :", "Targeted players to contact:")}{" "}
                      <strong>
                        {previewCampaign.brief?.eligible_critical_players ??
                          previewCampaign.exported_targets_count}{" "}
                        {t("joueurs", "players")}
                      </strong>{" "}
                      (
                      {previewCampaign.brief
                        ?.responsible_gambling_excluded_count ?? 0}{" "}
                      {t("exclus Jeu Responsable", "excluded Responsible Gaming")}).
                    </p>
                    <div className="rounded-lg border border-[#E5E7EB] bg-white p-3 text-xs text-[#121215]">
                      <p className="mb-1 font-semibold text-[#6B7280]">
                        {t("SMS standard inclus :", "Included SMS draft:")}
                      </p>
                      <p>{previewCampaign.sms_text}</p>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-[#6B7280]">
                    {t(
                      "Générez une première campagne sur l'onglet «Campagnes & SMS» pour prévisualiser le contenu exact ici.",
                      "Generate a first campaign in \"Campaigns & SMS\" to preview its exact content here."
                    )}
                  </p>
                )}

                <div className="flex flex-wrap gap-2 pt-1">
                  {(testEmail.trim().length > 0 || includePdf) && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#121215]">
                      <FileText className="h-3.5 w-3.5 text-[#B10036]" />
                      {t("Plan marketing (PDF)", "Marketing brief (PDF)")}
                    </span>
                  )}
                  {(testEmail.trim().length > 0 || includeExcel) && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#121215]">
                      <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-700" />
                      {t("Liste des joueurs (Excel)", "Player list (Excel)")}
                    </span>
                  )}
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </AppShell>
  );
}
