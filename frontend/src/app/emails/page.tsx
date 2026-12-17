"use client";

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
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import type { CampaignItem, EmailScheduleItem } from "@/lib/types";

const FREQUENCY_LABELS: Record<EmailScheduleItem["frequency"], string> = {
  daily: "Chaque jour",
  weekly: "Chaque semaine",
  monthly: "Chaque mois",
};

function formatDate(iso: string | null): string {
  if (!iso) return "Jamais envoyé";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("fr-FR", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function EmailsPage() {
  const router = useRouter();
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

  const loadData = useCallback(
    async (activeSession: StoredSession) => {
      try {
        const [schedRes, cmpRes] = await Promise.all([
          fetchEmailSchedules(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
        ]);
        setSession(activeSession);
        setSchedules(schedRes.schedules ?? []);
        setSmtpConfigured(Boolean(schedRes.smtp_configured));
        const cmpList = cmpRes.campaigns ?? [];
        setCampaigns(cmpList);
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
      try {
        const [schedRes, cmpRes] = await Promise.all([
          fetchEmailSchedules(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
        ]);
        if (cancelled) return;
        setSession(activeSession);
        setSchedules(schedRes.schedules ?? []);
        setSmtpConfigured(Boolean(schedRes.smtp_configured));
        const cmpList = cmpRes.campaigns ?? [];
        setCampaigns(cmpList);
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
        if (!cancelled) {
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
        text: "Entrez l'adresse e-mail du responsable.",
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
      setSchedules((prev) => [created, ...prev]);
      setRecipientEmail("");
      setFeedback({
        type: "success",
        text: `Envoi automatique enregistré pour ${created.recipient_email} (${FREQUENCY_LABELS[created.frequency]}).`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Impossible d'enregistrer cette planification.",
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
      setSchedules((prev) =>
        prev.filter((item) => item.schedule_id !== scheduleId)
      );
      setFeedback({
        type: "success",
        text: "Destinataire retiré de la liste automatique.",
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Impossible de supprimer ce destinataire.",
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
      await loadData(session);
      const effectiveMode = res.mode || res.status || "";
      const isDryRun = effectiveMode === "dry_run_eml" || !smtpConfigured;
      if (isDryRun && res.eml_filename) {
        setLastEmlFilename(res.eml_filename);
      }
      setFeedback({
        type: "success",
        text: isDryRun
          ? `Mode démo local : aucun e-mail réel envoyé. Aperçu prêt (${res.sent_count} destinataire(s)) avec PDF et Excel — configurez SMTP dans .env pour l'envoi réel.`
          : `E-mail envoyé avec succès à ${res.sent_count} destinataire(s).`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Échec de l'envoi du rapport e-mail.",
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
            : "Impossible de télécharger l'aperçu (.eml).",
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
        Chargement...
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="mb-7 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            Rapports e-mail automatiques
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            Envoyez automatiquement le plan PDF et le fichier Excel des joueurs
            à vos responsables sur &laquo;{session.tenant.name}&raquo;.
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
            ? "Serveur SMTP configuré"
            : "Mode démo local (.eml)"}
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
            Fermer
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Gauche : Programmer un envoi + Tester maintenant */}
        <div className="space-y-6 xl:col-span-5">
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              Ajouter un destinataire
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              Choisissez qui reçoit les rapports et à quel rythme.
            </p>

            <form onSubmit={handleCreateSchedule} className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="sched-email"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Adresse e-mail du responsable
                </label>
                <input
                  id="sched-email"
                  type="email"
                  required
                  value={recipientEmail}
                  onChange={(e) => setRecipientEmail(e.target.value)}
                  placeholder="responsable.marketing@entreprise.com"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div>
                <span className="mb-1.5 block text-xs font-semibold text-[#1F2937]">
                  Fréquence d&apos;envoi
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
                        {FREQUENCY_LABELS[freq]}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-2 pt-1">
                <span className="block text-xs font-semibold text-[#1F2937]">
                  Pièces jointes incluses
                </span>
                <label className="flex cursor-pointer items-center gap-2.5 text-xs text-[#374151]">
                  <input
                    type="checkbox"
                    checked={includePdf}
                    onChange={(e) => setIncludePdf(e.target.checked)}
                    className="h-4 w-4 accent-[#B10036]"
                  />
                  <span>Joindre le plan marketing (PDF)</span>
                </label>
                <label className="flex cursor-pointer items-center gap-2.5 text-xs text-[#374151]">
                  <input
                    type="checkbox"
                    checked={includeExcel}
                    onChange={(e) => setIncludeExcel(e.target.checked)}
                    className="h-4 w-4 accent-[#B10036]"
                  />
                  <span>Joindre la liste des joueurs ciblés (Excel)</span>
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
                <span>Enregistrer la planification</span>
              </button>
            </form>
          </section>

          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              Envoyer un test maintenant
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              Laissez l&apos;e-mail vide pour envoyer à toute la liste
              programmée ci-contre.
            </p>

            <form onSubmit={handleSendNow} className="mt-4 space-y-3.5">
              <div>
                <label
                  htmlFor="test-campaign"
                  className="mb-1 block text-xs font-semibold text-[#1F2937]"
                >
                  Campagne à joindre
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
                      Aucune campagne générée (créez-en une d&apos;abord)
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
                  Adresse test (optionnel)
                </label>
                <input
                  id="test-email"
                  type="email"
                  value={testEmail}
                  onChange={(e) => setTestEmail(e.target.value)}
                  placeholder="mon.mail@entreprise.com"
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
                <span>Envoyer maintenant</span>
              </button>

              {!canSendNow && campaigns.length > 0 && (
                <p className="text-[11px] text-[#6B7280]">
                  Ajoutez au moins un destinataire ci-dessus ou saisissez une
                  adresse test.
                </p>
              )}

              {lastEmlFilename && (
                <button
                  type="button"
                  onClick={() => void handleDownloadEml()}
                  className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl border border-[#D1D5DB] bg-[#F9FAFB] px-4 py-2 text-xs font-semibold text-[#121215] hover:bg-[#F3F4F6]"
                >
                  <Download className="h-3.5 w-3.5 text-[#B10036]" />
                  <span>Télécharger l&apos;aperçu généré (.eml)</span>
                </button>
              )}
            </form>
          </section>
        </div>

        {/* Droite : Liste des destinataires + Aperçu réaliste */}
        <div className="space-y-6 xl:col-span-7">
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              Destinataires programmés ({schedules.length})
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
                  Aucun destinataire enregistré pour cette plateforme.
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
                        {FREQUENCY_LABELS[item.frequency]} · Dernier envoi :{" "}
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
                        aria-label={`Supprimer ${item.recipient_email}`}
                        className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#E5E7EB] px-2.5 py-1.5 text-xs font-medium text-[#B10036] hover:bg-[#B10036]/5 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                        <span>Retirer</span>
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          {/* Aperçu réaliste du mail reçu */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              Aperçu du mail reçu
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              Ce que recevront vos responsables dans leur boîte de réception
            </p>

            <div className="mt-4 overflow-hidden rounded-xl border border-[#E5E7EB] bg-[#FCFBFA]">
              <div className="border-b border-[#E5E7EB] bg-white px-4 py-3 text-xs text-[#4B5563]">
                <span className="font-semibold text-[#121215]">Objet :</span> [
                {session.tenant.name}] Plan de Rétention &amp; Cibles —{" "}
                {previewCampaign?.target_segment || "Joueurs prioritaires"}
              </div>
              <div className="border-t-2 border-[#B10036] p-5 text-xs sm:text-sm text-[#374151] space-y-3">
                <p className="font-semibold text-[#121215]">
                  Plateforme :{" "}
                  {session.tenant.domain &&
                  !session.tenant.domain.endsWith(".local")
                    ? `${session.tenant.name} (${session.tenant.domain})`
                    : session.tenant.name}
                </p>
                {previewCampaign ? (
                  <>
                    <p>
                      Joueurs ciblés à contacter :{" "}
                      <strong>
                        {previewCampaign.brief?.eligible_critical_players ??
                          previewCampaign.exported_targets_count}{" "}
                        joueurs
                      </strong>{" "}
                      (
                      {previewCampaign.brief
                        ?.responsible_gambling_excluded_count ?? 0}{" "}
                      exclus Jeu Responsable).
                    </p>
                    <div className="rounded-lg border border-[#E5E7EB] bg-white p-3 text-xs text-[#121215]">
                      <p className="mb-1 font-semibold text-[#6B7280]">
                        SMS standard inclus :
                      </p>
                      <p>{previewCampaign.sms_text}</p>
                    </div>
                  </>
                ) : (
                  <p className="text-xs text-[#6B7280]">
                    Générez une première campagne sur l&apos;onglet &laquo;Campagnes
                    &amp; SMS&raquo; pour prévisualiser le contenu exact ici.
                  </p>
                )}

                <div className="flex flex-wrap gap-2 pt-1">
                  {(testEmail.trim().length > 0 || includePdf) && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#121215]">
                      <FileText className="h-3.5 w-3.5 text-[#B10036]" />
                      Plan marketing (PDF)
                    </span>
                  )}
                  {(testEmail.trim().length > 0 || includeExcel) && (
                    <span className="inline-flex items-center gap-1.5 rounded-lg border border-[#E5E7EB] bg-white px-3 py-1.5 text-xs font-medium text-[#121215]">
                      <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-700" />
                      Liste des joueurs (Excel)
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
