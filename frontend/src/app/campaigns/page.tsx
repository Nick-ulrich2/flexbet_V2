"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Calendar,
  Check,
  CheckCircle2,
  Copy,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Loader2,
  Plus,
  Save,
  Search,
  ShieldCheck,
  Sparkles,
  Trophy,
  Users,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  downloadCampaignExport,
  fetchCampaigns,
  fetchChurnSummary,
  fetchMarketSnapshot,
  generateCampaign,
  updateCampaignSms,
} from "@/lib/api";
import { translatePersona, useLanguage } from "@/lib/i18n";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import type {
  CampaignItem,
  ChurnSummary,
  MarketMatch,
  PersonaSummary,
} from "@/lib/types";

type ViewTab = "new" | "list";
type RiskScope = "Critique" | "Modéré" | "at_risk";
type MatchChoiceMode = "auto" | "pick";

const PROMO_TAG_FR = "[Ajouter promo/offre dispo sur la plateforme si nécessaire]";
const PROMO_TAG_EN = "[Add active platform promo/offer if needed]";

export default function CampaignsPage() {
  const router = useRouter();
  const { lang, locale, t } = useLanguage();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [summary, setSummary] = useState<ChurnSummary | null>(null);
  const [personas, setPersonas] = useState<PersonaSummary[]>([]);
  const [matches, setMatches] = useState<MarketMatch[]>([]);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);

  const [activeTab, setActiveTab] = useState<ViewTab>("list");
  const [selectedId, setSelectedId] = useState<string>("");

  // Étape 1 : Qui contacter ?
  const [targetPersona, setTargetPersona] = useState<string>("ALL");
  const [riskScope, setRiskScope] = useState<RiskScope>("Critique");

  // Étape 2 : Quel match ?
  const [matchMode, setMatchMode] = useState<MatchChoiceMode>("auto");
  const [matchQuery, setMatchQuery] = useState<string>("");
  const [selectedMatchId, setSelectedMatchId] = useState<string>("");

  // Étape 3 : Offre / promo facultative
  const [promoNote, setPromoNote] = useState<string>("");

  // Éditeur SMS (Vue Mes campagnes)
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

  const formatCount = useCallback(
    (val: number) => val.toLocaleString(locale),
    [locale]
  );

  const formatShortDate = useCallback(
    (iso: string | null | undefined) => {
      if (!iso) return "";
      const parsed = new Date(iso);
      if (Number.isNaN(parsed.getTime())) return "";
      return parsed.toLocaleDateString(locale, {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    },
    [locale]
  );

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    const params = new URLSearchParams(window.location.search);
    const modeParam = params.get("mode");
    const personaParam = params.get("persona");
    const riskParam = params.get("risk");
    const matchIdParam = params.get("matchId");
    const matchLabelParam = params.get("match");

    let cancelled = false;
    async function init(activeSession: StoredSession) {
      try {
        const shouldLoadMatchesNow =
          modeParam === "new" || Boolean(matchIdParam || matchLabelParam);
        const [sum, list, mkt] = await Promise.all([
          fetchChurnSummary(activeSession.tenant.slug, activeSession.token),
          fetchCampaigns(activeSession.tenant.slug, activeSession.token),
          shouldLoadMatchesNow
            ? fetchMarketSnapshot(
                activeSession.tenant.slug,
                activeSession.token,
                500
              ).catch(() => null)
            : Promise.resolve(null),
        ]);
        if (cancelled) return;

        setSession(activeSession);
        setSummary(sum);
        const segs = sum.by_persona ?? [];
        setPersonas(segs);

        const loadedMatches = mkt?.matches ?? [];
        if (loadedMatches.length > 0) {
          setMatches(loadedMatches);
        }

        if (personaParam) {
          if (personaParam.toUpperCase() === "ALL") {
            setTargetPersona("ALL");
          } else if (segs.some((p) => p.persona === personaParam)) {
            setTargetPersona(personaParam);
          }
        }
        if (
          riskParam === "Critique" ||
          riskParam === "Modéré" ||
          riskParam === "at_risk"
        ) {
          setRiskScope(riskParam);
        }

        if (matchIdParam || matchLabelParam) {
          const found = loadedMatches.find(
            (m) =>
              (matchIdParam && m.external_match_id === matchIdParam) ||
              (matchLabelParam &&
                `${m.home_team} vs ${m.away_team}`.toLowerCase() ===
                  matchLabelParam.toLowerCase())
          );
          if (found) {
            setMatchMode("pick");
            setSelectedMatchId(found.external_match_id);
          } else if (matchLabelParam) {
            setMatchMode("pick");
            setMatchQuery(matchLabelParam);
          }
        } else if (loadedMatches.length > 0) {
          setSelectedMatchId(loadedMatches[0].external_match_id);
        }

        const items = list.campaigns ?? [];
        setCampaigns(items);
        if (items.length > 0) {
          setSelectedId(items[0].campaign_id);
          setEditableSms(items[0].sms_text || "");
        }

        const openNew =
          modeParam === "new" ||
          Boolean(matchIdParam || matchLabelParam || personaParam) ||
          items.length === 0;
        setActiveTab(openNew ? "new" : "list");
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

  useEffect(() => {
    if (activeTab !== "new" || !session || matches.length > 0) return;
    const activeSession = session;
    let cancelled = false;
    async function loadMatchesLazy() {
      try {
        const mkt = await fetchMarketSnapshot(
          activeSession.tenant.slug,
          activeSession.token,
          500
        );
        if (!cancelled && mkt?.matches) {
          setMatches(mkt.matches);
          if (mkt.matches.length > 0) {
            setSelectedMatchId((prev) => prev || mkt.matches[0].external_match_id);
          }
        }
      } catch {
        // Ignore if no matches loaded yet
      }
    }
    void loadMatchesLazy();
    return () => {
      cancelled = true;
    };
  }, [activeTab, session, matches.length]);

  const audienceCounts = useMemo(() => {
    const scopeRows =
      targetPersona === "ALL"
        ? personas
        : personas.filter((p) => p.persona === targetPersona);

    let urgent = 0;
    let moderate = 0;
    let segmentExcludedRg = 0;
    for (const p of scopeRows) {
      urgent += p.critical_count ?? 0;
      moderate += p.moderate_count ?? 0;
      segmentExcludedRg += p.excluded_rg_count ?? 0;
    }
    return {
      urgent,
      moderate,
      atRisk: urgent + moderate,
      segmentExcludedRg,
      brandExcludedRg: summary?.totals.excluded_rg ?? segmentExcludedRg,
    };
  }, [personas, targetPersona, summary]);

  const selectedAudienceCount =
    riskScope === "Critique"
      ? audienceCounts.urgent
      : riskScope === "Modéré"
        ? audienceCounts.moderate
        : audienceCounts.atRisk;

  const filteredMatches = useMemo(() => {
    const q = matchQuery.trim().toLowerCase();
    if (!q) return matches.slice(0, 80);
    return matches
      .filter(
        (m) =>
          m.home_team.toLowerCase().includes(q) ||
          m.away_team.toLowerCase().includes(q) ||
          m.competition.toLowerCase().includes(q)
      )
      .slice(0, 80);
  }, [matches, matchQuery]);

  const chosenMatch = useMemo(() => {
    if (matchMode !== "pick") return null;
    return (
      matches.find((m) => m.external_match_id === selectedMatchId) ??
      filteredMatches[0] ??
      null
    );
  }, [matchMode, matches, selectedMatchId, filteredMatches]);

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
    if (!session || personas.length === 0) {
      setFeedback({
        type: "error",
        text: t(
          "Importez d'abord une liste de joueurs sur la Vue d'ensemble avant de générer une campagne.",
          "Import a player list on Overview first before generating a campaign."
        ),
      });
      return;
    }
    if (selectedAudienceCount === 0) {
      setFeedback({
        type: "error",
        text: t(
          "Aucun joueur contactable ne correspond à cette sélection. Choisissez une autre priorité ou «Tous les profils».",
          "No contactable players match this selection. Choose another priority or \"All profiles\"."
        ),
      });
      return;
    }

    const leverText =
      chosenMatch !== null
        ? `${t("Réactivation sur", "Reactivation on")} ${chosenMatch.home_team} vs ${chosenMatch.away_team} (${chosenMatch.competition})`
        : riskScope === "Modéré"
          ? t("Fidélisation préventive avant décrochage", "Early retention before churn")
          : t("Réactivation urgente sur les grands matchs du moment", "Urgent reactivation on top matches");

    setGenerating(true);
    setFeedback(null);
    try {
      const created = await generateCampaign(
        session.tenant.slug,
        session.token,
        {
          target_persona: targetPersona || "ALL",
          risk_scope: riskScope,
          featured_match_id: chosenMatch?.external_match_id,
          lever: leverText,
          promo_note: promoNote.trim() || undefined,
          language: lang,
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
      setActiveTab("list");
      setCopied(false);
      setFeedback({
        type: "success",
        text: t(
          `Campagne prête : SMS rédigé + ${formatCount(created.exported_targets_count)} joueurs dans l'Excel (joueurs protégés exclus).`,
          `Campaign ready: SMS drafted + ${formatCount(created.exported_targets_count)} players in Excel (protected players excluded).`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Échec de la génération avec l'IA.",
                "AI campaign generation failed."
              ),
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
        text: t(`Fichier téléchargé : ${filename}`, `File downloaded: ${filename}`),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                `Impossible de télécharger le fichier ${kind.toUpperCase()}.`,
                `Unable to download ${kind.toUpperCase()} file.`
              ),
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
        text: t(
          "SMS enregistré et mis à jour dans le PDF et les futurs e-mails.",
          "SMS saved and updated in the PDF and future emails."
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t("Impossible d'enregistrer le SMS.", "Unable to save SMS."),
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
      : t("[LIEN DE VOTRE PLATEFORME]", "[YOUR PLATFORM LINK]");

  const smsCharCount = editableSms.length;
  const smsSegments = Math.max(1, Math.ceil(smsCharCount / 160));
  const activePromoTag = editableSms.includes(PROMO_TAG_FR)
    ? PROMO_TAG_FR
    : editableSms.includes(PROMO_TAG_EN)
      ? PROMO_TAG_EN
      : null;

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        {t("Chargement...", "Loading...")}
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      {/* En-tête avec un SEUL bouton Nouvelle campagne en haut */}
      <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            {t("Campagnes & SMS IA", "AI Campaigns & SMS")}
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            {t(
              `Préparez vos messages SMS et vos listes de joueurs à contacter sur «${session.tenant.name}».`,
              `Prepare SMS messages and player target lists for "${session.tenant.name}".`
            )}
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-[#E5E7EB] bg-white p-1 shadow-[0_1px_2px_rgba(18,18,21,0.04)]">
          <button
            type="button"
            onClick={() => setActiveTab("new")}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-xs sm:text-sm font-semibold transition-colors ${
              activeTab === "new"
                ? "bg-[#121215] text-white"
                : "text-[#374151] hover:bg-[#F9FAFB]"
            }`}
          >
            <Plus className="h-4 w-4" />
            <span>{t("Nouvelle campagne", "New campaign")}</span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("list")}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-xs sm:text-sm font-semibold transition-colors ${
              activeTab === "list"
                ? "bg-[#121215] text-white"
                : "text-[#374151] hover:bg-[#F9FAFB]"
            }`}
          >
            <FolderOpen className="h-4 w-4" />
            <span>
              {t("Mes campagnes", "My campaigns")} ({campaigns.length})
            </span>
          </button>
        </div>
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

      {loading ? (
        <div className="space-y-4">
          <div className="h-40 animate-pulse rounded-2xl bg-white border border-[#E5E7EB]" />
          <div className="h-40 animate-pulse rounded-2xl bg-white border border-[#E5E7EB]" />
        </div>
      ) : activeTab === "new" ? (
        /* ================= VUE 1 : NOUVELLE CAMPAGNE EN 3 ÉTAPES ================= */
        <form onSubmit={handleGenerate} className="mx-auto max-w-3xl space-y-6">
          {/* ÉTAPE 1 */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                1
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  {t("Qui voulez-vous contacter ?", "Who do you want to contact?")}
                </h2>
                <p className="text-xs text-[#6B7280]">
                  {t(
                    "Les chiffres ci-dessous correspondent exactement aux listes de la Vue d'ensemble.",
                    "These numbers match the exact contactable counts on the Overview page."
                  )}
                </p>
              </div>
            </div>

            <div className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="camp-persona"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  {t("Profil de joueurs", "Player profile")}
                </label>
                <select
                  id="camp-persona"
                  value={targetPersona}
                  onChange={(e) => setTargetPersona(e.target.value)}
                  disabled={generating || personas.length === 0}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                >
                  {personas.length === 0 ? (
                    <option value="ALL">
                      {t("Aucun profil analysé", "No profile analyzed")}
                    </option>
                  ) : (
                    <>
                      <option value="ALL">
                        {t("Tous les profils réunis", "All profiles combined")} (
                        {formatCount(
                          personas.reduce(
                            (acc, p) =>
                              acc + (p.critical_count ?? 0) + (p.moderate_count ?? 0),
                            0
                          )
                        )}{" "}
                        {t("à risque", "at risk")})
                      </option>
                      {personas.map((p) => (
                        <option key={p.persona} value={p.persona}>
                          {translatePersona(p.persona, lang)} (
                          {formatCount(p.critical_count)} {t("urgents", "urgent")} ·{" "}
                          {formatCount(p.moderate_count)} {t("à surveiller", "to monitor")})
                        </option>
                      ))}
                    </>
                  )}
                </select>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold text-[#1F2937]">
                  {t("Niveau de priorité", "Priority level")}
                </p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {(
                    [
                      {
                        id: "Critique" as const,
                        title: t("Départs urgents", "Urgent departures"),
                        desc: t(
                          "Joueurs prêts à partir bientôt",
                          "Players likely to leave soon"
                        ),
                        count: audienceCounts.urgent,
                      },
                      {
                        id: "Modéré" as const,
                        title: t("À surveiller", "To monitor"),
                        desc: t(
                          "Signes de baisse récente",
                          "Early signs of slowdown"
                        ),
                        count: audienceCounts.moderate,
                      },
                      {
                        id: "at_risk" as const,
                        title: t("Tous à risque", "All at risk"),
                        desc: t(
                          "Urgents + À surveiller réunis",
                          "Urgent + To monitor combined"
                        ),
                        count: audienceCounts.atRisk,
                      },
                    ]
                  ).map((opt) => {
                    const active = riskScope === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setRiskScope(opt.id)}
                        className={`flex cursor-pointer flex-col items-start rounded-xl border p-3.5 text-left transition-all ${
                          active
                            ? "border-[#B10036] bg-[#B10036]/[0.04] ring-1 ring-[#B10036]"
                            : "border-[#E5E7EB] bg-[#FCFBFA] hover:border-[#D1D5DB]"
                        }`}
                      >
                        <span className="text-xs font-semibold text-[#121215]">
                          {opt.title}
                        </span>
                        <span className="mt-1 font-serif text-2xl font-semibold text-[#B10036]">
                          {formatCount(opt.count)}
                        </span>
                        <span className="mt-1 text-[11px] text-[#6B7280]">
                          {opt.desc}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-col gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs text-emerald-950 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2">
                  <Users className="h-4 w-4 shrink-0 text-emerald-700" />
                  <span>
                    <strong className="text-sm">
                      {formatCount(selectedAudienceCount)} {t("joueurs", "players")}
                    </strong>{" "}
                    {t(
                      "seront exportés dans votre fichier Excel pour recevoir le SMS.",
                      "will be exported into your Excel file to receive the SMS."
                    )}
                  </span>
                </div>
                <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-emerald-800">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                  {formatCount(audienceCounts.segmentExcludedRg)}{" "}
                  {t("joueurs protégés exclus", "protected players excluded")}
                </span>
              </div>
            </div>
          </section>

          {/* ÉTAPE 2 */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                2
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  {t("Quel match mettre en avant ?", "Which match should be featured?")}
                </h2>
                <p className="text-xs text-[#6B7280]">
                  {t(
                    "L'IA mentionne le match et ses vraies cotes pour donner envie au joueur de revenir.",
                    "AI highlights the match and its live odds to bring players back."
                  )}
                </p>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap gap-2.5">
              <button
                type="button"
                onClick={() => setMatchMode("auto")}
                className={`cursor-pointer rounded-xl px-4 py-2 text-xs font-semibold transition-colors ${
                  matchMode === "auto"
                    ? "bg-[#121215] text-white"
                    : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                }`}
              >
                {t(
                  "Laisser l'IA choisir le meilleur match (recommandé)",
                  "Let AI pick the best match (recommended)"
                )}
              </button>

              <button
                type="button"
                onClick={() => setMatchMode("pick")}
                className={`cursor-pointer rounded-xl px-4 py-2 text-xs font-semibold transition-colors ${
                  matchMode === "pick"
                    ? "bg-[#121215] text-white"
                    : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                }`}
              >
                {t("Choisir un match précis", "Pick a specific match")} ({matches.length}{" "}
                {t("disponibles", "available")})
              </button>
            </div>

            {matchMode === "pick" && (
              <div className="mt-4 space-y-3 rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] p-4">
                <div className="relative">
                  <Search
                    aria-hidden="true"
                    className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6B7280]"
                  />
                  <input
                    type="search"
                    value={matchQuery}
                    onChange={(e) => setMatchQuery(e.target.value)}
                    placeholder={t(
                      "Rechercher une équipe ou compétition...",
                      "Search a team or competition..."
                    )}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white py-2 pl-9 pr-3 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                  />
                </div>

                {filteredMatches.length === 0 ? (
                  <p className="text-xs text-[#6B7280]">
                    {t(
                      "Aucun match trouvé pour cette recherche. Essayez un autre nom d'équipe ou passez en mode automatique.",
                      "No matches found. Try another team name or switch to automatic selection."
                    )}
                  </p>
                ) : (
                  <select
                    aria-label={t("Sélectionner un match", "Select a match")}
                    value={chosenMatch?.external_match_id ?? ""}
                    onChange={(e) => setSelectedMatchId(e.target.value)}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3 py-2.5 text-xs sm:text-sm font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                  >
                    {filteredMatches.map((m) => {
                      const statusTag =
                        m.match_status === "live"
                          ? `[${t("EN DIRECT", "LIVE")}] `
                          : "";
                      const oddsText = m.odds?.["1"]
                        ? ` · ${t("Cotes", "Odds")} ${m.odds["1"]} / ${m.odds.X ?? "—"} / ${
                            m.odds["2"] ?? "—"
                          }`
                        : "";
                      return (
                        <option
                          key={m.external_match_id}
                          value={m.external_match_id}
                        >
                          {statusTag}
                          {m.home_team} vs {m.away_team} ({m.competition})
                          {oddsText}
                        </option>
                      );
                    })}
                  </select>
                )}

                {chosenMatch && (
                  <div className="flex items-center gap-2 text-xs text-[#4B5563]">
                    <Trophy className="h-3.5 w-3.5 text-[#B10036]" />
                    <span>
                      {t("Match sélectionné :", "Selected match:")}{" "}
                      <strong className="text-[#121215]">
                        {chosenMatch.home_team} vs {chosenMatch.away_team}
                      </strong>{" "}
                      ({chosenMatch.competition})
                    </span>
                  </div>
                )}
              </div>
            )}
          </section>

          {/* ÉTAPE 3 */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                3
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  {t(
                    "Avez-vous une offre ou promo à mentionner ?",
                    "Any offer or promo to mention?"
                  )}{" "}
                  <span className="font-sans text-xs font-normal text-[#6B7280]">
                    ({t("facultatif", "optional")})
                  </span>
                </h2>
                <p className="text-xs text-[#6B7280]">
                  {t(
                    "Si vous laissez ce champ vide, l'IA mettra un petit repère dans le SMS pour que vous puissiez ajouter une promo plus tard.",
                    "If left blank, AI adds a clear placeholder in the SMS so you can insert a promo later."
                  )}
                </p>
              </div>
            </div>

            <div className="mt-4">
              <input
                id="camp-promo"
                type="text"
                value={promoNote}
                onChange={(e) => setPromoNote(e.target.value)}
                placeholder={t(
                  "Ex. Bonus 10% sur votre prochain dépôt aujourd'hui",
                  "e.g. 10% bonus on your next deposit today"
                )}
                className="w-full rounded-xl border border-[#D1D5DB] bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
              />
            </div>

            <div className="mt-6 flex flex-col gap-3 border-t border-[#E5E7EB] pt-5 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-[#6B7280]">
                {t(
                  "L'IA génère le SMS, le plan PDF et votre liste Excel prête à utiliser.",
                  "AI generates the SMS, PDF action brief, and ready-to-use Excel target list."
                )}
              </p>

              <button
                type="submit"
                disabled={
                  generating ||
                  personas.length === 0 ||
                  selectedAudienceCount === 0
                }
                className="inline-flex cursor-pointer items-center justify-center gap-2 rounded-xl bg-[#B10036] px-6 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:cursor-not-allowed disabled:opacity-60"
              >
                {generating ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Sparkles className="h-4 w-4" />
                )}
                <span>
                  {generating
                    ? t("Rédaction du SMS en cours...", "Drafting SMS...")
                    : `${t(
                        "Générer mon SMS et ma liste",
                        "Generate SMS & target list"
                      )} (${formatCount(selectedAudienceCount)} ${t(
                        "joueurs",
                        "players"
                      )})`}
                </span>
              </button>
            </div>
          </section>
        </form>
      ) : campaigns.length === 0 ? (
        /* ================= AUCUNE CAMPAGNE ================= */
        <section className="mx-auto max-w-2xl rounded-2xl border border-dashed border-[#D1D5DB] bg-white p-10 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-[#B10036]" />
          <h2 className="mt-3 font-serif text-xl font-semibold text-[#121215]">
            {t("Aucune campagne créée pour le moment", "No campaigns created yet")}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-xs sm:text-sm text-[#6B7280]">
            {t(
              "Créez votre première campagne en 3 étapes pour obtenir un SMS prêt à envoyer et votre fichier Excel de joueurs.",
              "Create your first campaign in 3 steps to get a ready-to-send SMS and player Excel file."
            )}
          </p>
          <button
            type="button"
            onClick={() => setActiveTab("new")}
            className="mt-5 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#8E002B]"
          >
            <Plus className="h-4 w-4" />
            <span>{t("Créer ma première campagne", "Create my first campaign")}</span>
          </button>
        </section>
      ) : (
        /* ================= VUE 2 : MES CAMPAGNES (SANS BOUTON DOUBLON) ================= */
        <div className="mx-auto max-w-4xl space-y-6">
          <div className="flex items-center gap-3 rounded-2xl border border-[#E5E7EB] bg-white p-4 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <Calendar className="h-4 w-4 shrink-0 text-[#6B7280]" />
            <select
              aria-label={t(
                "Choisir une campagne enregistrée",
                "Select a saved campaign"
              )}
              value={selectedCampaign?.campaign_id ?? ""}
              onChange={(e) => {
                const found = campaigns.find(
                  (c) => c.campaign_id === e.target.value
                );
                if (found) selectCampaign(found);
              }}
              className="w-full rounded-xl border border-[#D1D5DB] bg-[#FCFBFA] px-3 py-2 text-xs sm:text-sm font-semibold text-[#121215] focus:border-[#B10036] focus:bg-white focus:outline-none"
            >
              {campaigns.map((c) => {
                const dt = formatShortDate(c.created_at_utc);
                return (
                  <option key={c.campaign_id} value={c.campaign_id}>
                    {dt ? `${dt} · ` : ""}
                    {c.title} ({formatCount(c.exported_targets_count)}{" "}
                    {t("joueurs", "players")})
                  </option>
                );
              })}
            </select>
          </div>

          {selectedCampaign && (
            <>
              {/* CARTE 1 : RÉSUMÉ & TÉLÉCHARGEMENTS */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-800">
                        <ShieldCheck className="h-3.5 w-3.5" />
                        {formatCount(
                          selectedCampaign.brief
                            ?.responsible_gambling_excluded_count ?? 0
                        )}{" "}
                        {t("joueurs protégés exclus", "protected players excluded")}
                      </span>
                      <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-1 text-[11px] font-semibold text-[#121215]">
                        {formatCount(selectedCampaign.exported_targets_count)}{" "}
                        {t("joueurs à contacter", "players to contact")}
                      </span>
                    </div>

                    <h2 className="mt-2.5 font-serif text-2xl font-semibold text-[#121215]">
                      {selectedCampaign.title}
                    </h2>
                    <p className="mt-1 text-xs text-[#6B7280]">
                      {t("Cible :", "Target:")}{" "}
                      <strong className="text-[#121215]">
                        {selectedCampaign.target_segment}
                      </strong>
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
                      <span>{t("Télécharger le plan (PDF)", "Download brief (PDF)")}</span>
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
                      <span>
                        {t("Télécharger la liste (Excel)", "Download list (Excel)")}
                      </span>
                    </button>
                  </div>
                </div>
              </section>

              {/* CARTE 2 : SMS PRÊT À ENVOYER */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-serif text-xl font-semibold text-[#121215]">
                      {t("SMS prêt à envoyer", "Ready-to-send SMS")}
                    </h3>
                    <p className="text-xs text-[#6B7280]">
                      {t(
                        "Modifiez le texte si besoin, enregistrez, puis copiez-le dans votre outil d'envoi SMS.",
                        "Edit if needed, save, then copy it into your SMS sending tool."
                      )}
                    </p>
                  </div>

                  <span className="rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3 py-1 text-xs font-medium text-[#374151] tabular-nums">
                    {smsCharCount} / 160 {t("caractères", "chars")} · {smsSegments} SMS
                  </span>
                </div>

                {activePromoTag && (
                  <p className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900">
                    {t("Pensez à remplacer", "Remember to replace")}{" "}
                    <strong>{activePromoTag}</strong>{" "}
                    {t(
                      "par votre code promo ou à effacer cette mention avant l'envoi.",
                      "with your promo code or remove this note before sending."
                    )}
                  </p>
                )}

                <textarea
                  rows={4}
                  value={editableSms}
                  onChange={(e) => setEditableSms(e.target.value)}
                  aria-label={t("Texte du SMS marketing", "Marketing SMS text")}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-[#FCFBFA] p-4 text-sm leading-relaxed text-[#121215] focus:border-[#B10036] focus:bg-white focus:outline-none"
                />

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <span className="text-xs text-[#6B7280]">
                    {t("Lien inclus :", "Included link:")}{" "}
                    <strong className="text-[#121215]">{displayTargetUrl}</strong>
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
                        {savingSms
                          ? t("Enregistrement...", "Saving...")
                          : t("Enregistrer", "Save")}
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
                      <span>{copied ? t("Copié !", "Copied!") : t("Copier le SMS", "Copy SMS")}</span>
                    </button>
                  </div>
                </div>
              </section>

              {/* CARTE 3 : PLAN D'ACTION */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)] space-y-5">
                <h3 className="font-serif text-xl font-semibold text-[#121215]">
                  {t("Plan d'action pour l'équipe", "Team action plan")}
                </h3>

                <div className="rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] p-4">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                    {t("Objectif", "Objective")}
                  </p>
                  <p className="mt-1 text-sm text-[#121215]">
                    {selectedCampaign.brief?.campaign_objective}
                  </p>
                </div>

                {selectedCampaign.brief?.featured_matches?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      {t("Match(s) mis en avant", "Featured match(es)")}
                    </h4>
                    <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {selectedCampaign.brief.featured_matches.map((m, idx) => (
                        <div
                          key={`${m.match_label}-${idx}`}
                          className="rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] p-3.5 text-xs"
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
                      {t("Étapes à suivre", "Action steps")}
                    </h4>
                    <ol className="mt-2 list-decimal space-y-1.5 pl-4 text-xs text-[#374151]">
                      {(
                        selectedCampaign.brief?.operational_instructions ?? []
                      ).map((step, i) => (
                        <li key={i}>{step}</li>
                      ))}
                    </ol>
                  </div>

                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      {t("Règles & paiements locaux", "Compliance & local payments")}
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
      )}
    </AppShell>
  );
}
