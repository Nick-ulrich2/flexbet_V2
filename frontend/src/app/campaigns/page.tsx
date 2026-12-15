"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  FileSpreadsheet,
  FileText,
  Loader2,
  Save,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  downloadCampaignExport,
  fetchCampaigns,
  fetchChurnSummary,
  generateCampaign,
  updateCampaignSms,
} from "@/lib/api";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import type { CampaignItem, PersonaSummary } from "@/lib/types";

const PROMO_TAG = "[Ajouter promo/offre dispo sur la plateforme si nécessaire]";

export default function CampaignsPage() {
  const router = useRouter();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [personas, setPersonas] = useState<PersonaSummary[]>([]);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");

  const [targetPersona, setTargetPersona] = useState<string>("");
  const [lever, setLever] = useState<string>("Réactivation Match Phare & Rétention");
  const [promoNote, setPromoNote] = useState<string>("");
  const [editableSms, setEditableSms] = useState<string>("");

  const [loading, setLoading] = useState<boolean>(true);
  const [generating, setGenerating] = useState<boolean>(false);
  const [savingSms, setSavingSms] = useState<boolean>(false);
  const [exportingKind, setExportingKind] = useState<"pdf" | "excel" | null>(
    null
  );
  const [copied, setCopied] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    const params = new URLSearchParams(window.location.search);
    const matchFromUrl = params.get("match");
    const personaFromUrl = params.get("persona") || undefined;

    let cancelled = false;
    async function init(activeSession: StoredSession) {
      try {
        const [sum, list] = await Promise.all([
          fetchChurnSummary(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
        ]);
        if (cancelled) return;
        setSession(activeSession);
        if (matchFromUrl) {
          setLever(`Réactivation sur l'affiche : ${matchFromUrl}`);
        }
        const segs = sum.by_persona ?? [];
        setPersonas(segs);
        setTargetPersona((prev) => {
          if (personaFromUrl && segs.some((p) => p.persona === personaFromUrl)) {
            return personaFromUrl;
          }
          if (prev && segs.some((p) => p.persona === prev)) return prev;
          return segs[0]?.persona ?? "";
        });

        const items = list.campaigns ?? [];
        setCampaigns(items);
        if (items.length > 0) {
          setSelectedId((prev) =>
            prev && items.some((c) => c.campaign_id === prev)
              ? prev
              : items[0].campaign_id
          );
          setEditableSms((prev) => prev || items[0].sms_text || "");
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
                : "Impossible de charger les campagnes.",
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

  const selectedCampaign = useMemo(
    () => campaigns.find((c) => c.campaign_id === selectedId) ?? null,
    [campaigns, selectedId]
  );

  function selectCampaign(item: CampaignItem) {
    setSelectedId(item.campaign_id);
    setEditableSms(item.sms_text || "");
    setCopied(false);
  }

  async function handleGenerate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!session || !targetPersona) {
      setFeedback({
        type: "error",
        text: "Importez d'abord une liste de joueurs sur la Vue d'ensemble avant de générer une campagne.",
      });
      return;
    }

    setGenerating(true);
    setFeedback(null);
    try {
      const created = await generateCampaign(
        session.tenant.slug,
        session.token,
        {
          target_persona: targetPersona,
          lever: lever.trim() || "Réactivation Match Phare & Rétention",
          promo_note: promoNote.trim() || undefined,
          use_prod_fallback: false,
        }
      );

      const newItem: CampaignItem = {
        campaign_id: created.campaign_id,
        title: created.brief.brief_title,
        target_segment: created.brief.target_segment,
        sms_text: created.brief.sms_draft.sms_text,
        sms_target_url: created.brief.sms_draft.target_url,
        pdf_path: created.pdf_path,
        excel_path: created.excel_path,
        exported_targets_count: created.exported_targets_count,
        model_used: created.model_used,
        brief: created.brief,
        kpi_meta: created.kpi_meta,
        created_at_utc: created.created_at_utc,
      };

      setCampaigns((prev) => [newItem, ...prev]);
      setSelectedId(newItem.campaign_id);
      setEditableSms(newItem.sms_text);
      setFeedback({
        type: "success",
        text: `Plan marketing, SMS et fichiers PDF / Excel prêts (${created.exported_targets_count} joueurs ciblés).`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Échec de la génération avec l'IA.",
      });
    } finally {
      setGenerating(false);
    }
  }

  async function handleDownload(kind: "pdf" | "excel") {
    if (!session || !selectedCampaign) return;
    setExportingKind(kind);
    setFeedback(null);
    try {
      const filename = await downloadCampaignExport(
        session.tenant.slug,
        session.token,
        selectedCampaign.campaign_id,
        kind
      );
      setFeedback({
        type: "success",
        text: `Fichier téléchargé : ${filename}`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : `Impossible de télécharger le fichier ${kind.toUpperCase()}.`,
      });
    } finally {
      setExportingKind(null);
    }
  }

  async function handleCopySms() {
    if (!editableSms) return;
    try {
      await navigator.clipboard.writeText(editableSms);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  async function handleSaveSms() {
    if (!session || !selectedCampaign) return;
    setSavingSms(true);
    setFeedback(null);
    try {
      const res = await updateCampaignSms(
        session.tenant.slug,
        session.token,
        selectedCampaign.campaign_id,
        editableSms
      );
      setEditableSms(res.sms_text);
      setCampaigns((prev) =>
        prev.map((c) =>
          c.campaign_id === selectedCampaign.campaign_id
            ? {
                ...c,
                sms_text: res.sms_text,
                brief: {
                  ...c.brief,
                  sms_draft: { ...c.brief.sms_draft, sms_text: res.sms_text },
                },
              }
            : c
        )
      );
      setFeedback({
        type: "success",
        text: "SMS enregistré et mis à jour dans le PDF et les futurs e-mails.",
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Impossible d'enregistrer le SMS.",
      });
    } finally {
      setSavingSms(false);
    }
  }

  const smsModified =
    Boolean(selectedCampaign) &&
    editableSms.trim() !== (selectedCampaign?.sms_text || "").trim();
  const displayTargetUrl =
    selectedCampaign?.sms_target_url &&
    !selectedCampaign.sms_target_url.includes(".local")
      ? selectedCampaign.sms_target_url
      : "[LIEN DE VOTRE PLATEFORME]";

  const smsCharCount = editableSms.length;
  const smsSegments = Math.max(1, Math.ceil(smsCharCount / 160));
  const hasPromoTag = editableSms.includes(PROMO_TAG);

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Chargement...
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="mb-7">
        <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
          Campagnes &amp; SMS IA
        </h1>
        <p className="mt-1 text-sm text-[#6B7280]">
          Créez le plan marketing et le SMS prêt à copier pour &laquo;
          {session.tenant.name}&raquo;, puis téléchargez le PDF et l&apos;Excel.
        </p>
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
        {/* Colonne gauche : Générateur + Historique */}
        <div className="space-y-6 xl:col-span-5">
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-xl font-semibold text-[#121215]">
              Nouvelle campagne IA
            </h2>
            <p className="mt-1 text-xs text-[#6B7280]">
              L&apos;assistant rédige le cahier des charges, choisit les matchs
              du moment et exclut les joueurs protégés.
            </p>

            <form onSubmit={handleGenerate} className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="camp-persona"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Groupe de joueurs ciblé
                </label>
                <select
                  id="camp-persona"
                  value={targetPersona}
                  onChange={(e) => setTargetPersona(e.target.value)}
                  disabled={generating || personas.length === 0}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                >
                  {personas.length === 0 ? (
                    <option value="">Aucun groupe analysé</option>
                  ) : (
                    personas.map((p) => (
                      <option key={p.persona} value={p.persona}>
                        {p.persona} ({p.critical_count} urgents ·{" "}
                        {p.moderate_count} à surveiller)
                      </option>
                    ))
                  )}
                </select>
              </div>

              <div>
                <label
                  htmlFor="camp-lever"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Match ou idée principale du message
                </label>
                <input
                  id="camp-lever"
                  type="text"
                  required
                  value={lever}
                  onChange={(e) => setLever(e.target.value)}
                  placeholder="Ex. Réactivation Match Phare & Rétention"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <div>
                <label
                  htmlFor="camp-promo"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Note sur une promo en cours (optionnel)
                </label>
                <input
                  id="camp-promo"
                  type="text"
                  value={promoNote}
                  onChange={(e) => setPromoNote(e.target.value)}
                  placeholder="Ex. Bonus 10% dépôt EcoCash ce week-end"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                />
              </div>

              <button
                type="submit"
                disabled={generating || personas.length === 0}
                className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:cursor-not-allowed disabled:opacity-60"
              >
                {generating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>
                  {generating
                    ? "Génération en cours..."
                    : "Générer le plan & le SMS"}
                </span>
              </button>
            </form>
          </section>

          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <h2 className="font-serif text-lg font-semibold text-[#121215]">
              Campagnes récentes
            </h2>
            {loading ? (
              <div className="mt-4 space-y-2.5">
                <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
                <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
              </div>
            ) : campaigns.length === 0 ? (
              <p className="mt-3 text-xs text-[#6B7280]">
                Aucune campagne créée pour le moment sur cette plateforme.
              </p>
            ) : (
              <ul className="mt-4 space-y-2.5">
                {campaigns.map((item) => {
                  const active = item.campaign_id === selectedId;
                  return (
                    <li key={item.campaign_id}>
                      <button
                        type="button"
                        onClick={() => selectCampaign(item)}
                        className={`w-full cursor-pointer rounded-xl border p-3.5 text-left transition-colors ${
                          active
                            ? "border-[#B10036] bg-[#B10036]/[0.04]"
                            : "border-[#E5E7EB] bg-[#FCFBFA] hover:border-[#D1D5DB]"
                        }`}
                      >
                        <p className="text-xs sm:text-sm font-semibold text-[#121215]">
                          {item.title}
                        </p>
                        <p className="mt-1 text-[11px] text-[#6B7280]">
                          {item.target_segment} · {item.exported_targets_count}{" "}
                          cibles exportées
                        </p>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </div>

        {/* Colonne droite : SMS modifiable + PDF/Excel + Plan marketing */}
        <div className="space-y-6 xl:col-span-7">
          {!selectedCampaign ? (
            <section className="rounded-2xl border border-dashed border-[#D1D5DB] bg-white p-10 text-center">
              <Sparkles className="mx-auto h-7 w-7 text-[#B10036]" />
              <h2 className="mt-3 font-serif text-xl font-semibold text-[#121215]">
                Prêt à créer votre campagne
              </h2>
              <p className="mx-auto mt-2 max-w-md text-xs sm:text-sm text-[#6B7280]">
                Choisissez un groupe de joueurs à gauche puis cliquez sur
                &laquo;Générer le plan &amp; le SMS&raquo; pour voir le résultat
                ici.
              </p>
            </section>
          ) : (
            <>
              {/* Barre titre + boutons PDF & Excel */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
                      <ShieldCheck className="h-3.5 w-3.5" />
                      Joueurs protégés exclus (
                      {selectedCampaign.brief
                        ?.responsible_gambling_excluded_count ?? 0}
                      )
                    </span>
                    <h2 className="mt-2 font-serif text-2xl font-semibold text-[#121215]">
                      {selectedCampaign.title}
                    </h2>
                    <p className="mt-1 text-xs text-[#6B7280]">
                      Groupe ciblé :{" "}
                      <strong className="text-[#121215]">
                        {selectedCampaign.target_segment}
                      </strong>{" "}
                      · {selectedCampaign.exported_targets_count} cibles dans
                      l&apos;Excel
                    </p>
                  </div>

                  <div className="flex flex-wrap gap-2.5">
                    <button
                      type="button"
                      disabled={exportingKind !== null}
                      onClick={() => void handleDownload("pdf")}
                      className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2 text-xs font-semibold text-[#121215] hover:bg-[#F9FAFB] disabled:opacity-60"
                    >
                      {exportingKind === "pdf" ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileText className="h-3.5 w-3.5 text-[#B10036]" />
                      )}
                      <span>Télécharger PDF</span>
                    </button>

                    <button
                      type="button"
                      disabled={exportingKind !== null}
                      onClick={() => void handleDownload("excel")}
                      className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2 text-xs font-semibold text-[#121215] hover:bg-[#F9FAFB] disabled:opacity-60"
                    >
                      {exportingKind === "excel" ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileSpreadsheet className="h-3.5 w-3.5 text-emerald-700" />
                      )}
                      <span>Télécharger Excel (RG exclus)</span>
                    </button>
                  </div>
                </div>
              </section>

              {/* Éditeur SMS modifiable */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-serif text-xl font-semibold text-[#121215]">
                      SMS prêt à envoyer
                    </h3>
                    <p className="text-xs text-[#6B7280]">
                      Modifiable librement avant de l&apos;envoyer à vos joueurs
                    </p>
                  </div>

                  <span className="rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3 py-1 text-xs font-medium text-[#374151] tabular-nums">
                    {smsCharCount} / 160 caractères · {smsSegments} segment(s)
                    SMS
                  </span>
                </div>

                {hasPromoTag && (
                  <p className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900">
                    Pensez à remplacer la mention{" "}
                    <strong>{PROMO_TAG}</strong> par le lien ou code promo de
                    votre plateforme si vous souhaitez en offrir un.
                  </p>
                )}

                <textarea
                  rows={4}
                  value={editableSms}
                  onChange={(e) => setEditableSms(e.target.value)}
                  aria-label="Texte du SMS marketing"
                  className="w-full rounded-xl border border-[#D1D5DB] bg-[#FCFBFA] p-4 text-sm leading-relaxed text-[#121215] focus:border-[#B10036] focus:bg-white focus:outline-none"
                />

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <span className="text-xs text-[#6B7280]">
                    Lien inclus :{" "}
                    <strong className="text-[#121215]">
                      {displayTargetUrl}
                    </strong>
                  </span>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={savingSms || !smsModified}
                      onClick={() => void handleSaveSms()}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
                        smsModified
                          ? "bg-[#B10036] text-white hover:bg-[#8E002B]"
                          : "border border-[#D1D5DB] bg-white text-[#374151]"
                      }`}
                    >
                      {savingSms ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Save className="h-3.5 w-3.5" />
                      )}
                      <span>
                        {savingSms ? "Enregistrement..." : "Enregistrer le SMS"}
                      </span>
                    </button>

                    <button
                      type="button"
                      onClick={() => void handleCopySms()}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-[#121215] px-4 py-2 text-xs font-semibold text-white hover:bg-[#B10036]"
                    >
                      {copied ? (
                        <Check className="h-3.5 w-3.5" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                      <span>{copied ? "Copié !" : "Copier le SMS"}</span>
                    </button>
                  </div>
                </div>
              </section>

              {/* Cahier des charges structuré */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)] space-y-5">
                <h3 className="font-serif text-xl font-semibold text-[#121215]">
                  Plan d&apos;action marketing
                </h3>

                <div>
                  <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                    Objectif principal
                  </h4>
                  <p className="mt-1 text-sm text-[#121215]">
                    {selectedCampaign.brief?.campaign_objective}
                  </p>
                </div>

                {selectedCampaign.brief?.featured_matches?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      Matchs recommandés
                    </h4>
                    <div className="mt-2 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                      {selectedCampaign.brief.featured_matches.map((m, idx) => (
                        <div
                          key={`${m.match_label}-${idx}`}
                          className="rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] p-3 text-xs"
                        >
                          <p className="font-semibold text-[#121215]">
                            {m.match_label}
                          </p>
                          <p className="mt-0.5 text-[#6B7280]">
                            {m.competition} · {m.suggested_odds_angle}
                          </p>
                          <p className="mt-1.5 text-[#374151]">
                            {m.campaign_hook}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      Étapes pour l&apos;équipe
                    </h4>
                    <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs text-[#374151]">
                      {(
                        selectedCampaign.brief?.operational_instructions ?? []
                      ).map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      Règles de sécurité &amp; paiements
                    </h4>
                    <ul className="mt-2 list-disc space-y-1.5 pl-4 text-xs text-[#374151]">
                      {(selectedCampaign.brief?.compliance_guardrails ?? []).map(
                        (rule, i) => (
                          <li key={i}>{rule}</li>
                        )
                      )}
                      {(
                        selectedCampaign.brief?.local_payment_integration ?? []
                      ).map((pay, i) => (
                        <li key={`pay-${i}`}>{pay}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </section>
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}
