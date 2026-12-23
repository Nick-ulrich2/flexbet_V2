"use client";

/**
 * CONTEXTE DE LA PAGE `/campaigns` (Campagnes IA Gemini, SMS, PDF & Excel) :
 * - Ce que fait le marketeur : génère un plan d'action complet en FR ou EN, relit
 *   et ajuste le SMS dans l'aperçu téléphone, puis télécharge le PDF et l'Excel.
 * - Routes backend appelées :
 *   - `GET /workspace/{slug}/campaigns` (historique des campagnes).
 *   - `POST /workspace/{slug}/campaigns/generate` (lancement Gemini + exports).
 *   - `PATCH /workspace/{slug}/campaigns/{id}/sms` (sauvegarde du SMS édité).
 *   - `GET /workspace/{slug}/campaigns/{id}/pdf` et `/excel`.
 * - En cas d'échec de génération, vérifier `GEMINI_API_KEY` dans `.env` côté backend.
 */

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Loader2,
  MessageSquare,
  Plus,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";

import {
  CampaignActionPlanTabs,
  type PlanTab,
} from "@/components/campaigns/CampaignActionPlanTabs";
import { CampaignSmsPanel } from "@/components/campaigns/CampaignSmsPanel";
import {
  LIVE_MARKETING_IDEAS,
  NewCampaignForm,
  type LiveIdea,
  type MatchMode,
} from "@/components/campaigns/NewCampaignForm";
import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  downloadCampaignExport,
  fetchCampaigns,
  fetchCampaignPosterUrl,
  fetchChurnSummary,
  fetchMarketSnapshot,
  generateCampaign,
  refreshSportsFeed,
  updateCampaignSms,
} from "@/lib/api";
import { translatePersona, useLanguage } from "@/lib/i18n";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type {
  CampaignItem,
  ChurnSummary,
  MarketMatch,
} from "@/lib/types";

interface CampaignsCachePayload {
  campaigns: CampaignItem[];
  summary: ChurnSummary | null;
}

interface CampaignMatchesCachePayload {
  matches: MarketMatch[];
  totalMatchesCount: number;
}

type PageTab = "campaigns" | "new";

// Calcule le nombre de SMS facturés selon la longueur standard GSM-7.
function computeSmsSegments(text: string): number {
  const len = text.length;
  if (len === 0) return 0;
  if (len <= 160) return 1;
  if (len <= 306) return 2;
  return Math.ceil(len / 153);
}

export default function CampaignsPage() {
  const router = useRouter();
  const { lang, locale, t } = useLanguage();

  const [session, setSession] = useState<StoredSession | null>(null);
  const [campaigns, setCampaigns] = useState<CampaignItem[]>([]);
  const [summary, setSummary] = useState<ChurnSummary | null>(null);
  const [matches, setMatches] = useState<MarketMatch[]>([]);
  const [totalMatchesCount, setTotalMatchesCount] = useState<number>(0);

  const [selectedId, setSelectedId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<PageTab>("campaigns");
  const [planTab, setPlanTab] = useState<PlanTab>("strategy");

  const [smsDraft, setSmsDraft] = useState<string>("");
  const [savingSms, setSavingSms] = useState<boolean>(false);
  const [copiedSms, setCopiedSms] = useState<boolean>(false);
  const [downloadingKind, setDownloadingKind] = useState<"pdf" | "excel" | "poster" | null>(null);
  const [posterPreviewUrl, setPosterPreviewUrl] = useState<string | null>(null);
  const [posterDims, setPosterDims] = useState<{
    url: string;
    w: number;
    h: number;
  } | null>(null);

  // Formulaire "+ Nouvelle campagne"
  const [targetPersona, setTargetPersona] = useState<string>("ALL");
  const [riskScope, setRiskScope] = useState<"at_risk" | "Critique" | "Modéré">("at_risk");
  const [matchMode, setMatchMode] = useState<MatchMode>("auto");
  const [featuredMatchId, setFeaturedMatchId] = useState<string>("");
  const [matchQuery, setMatchQuery] = useState<string>("");
  const [campaignLang, setCampaignLang] = useState<"fr" | "en">(lang);
  const [selectedLiveIdeaId, setSelectedLiveIdeaId] = useState<string>("");
  const [lever, setLever] = useState<string>(
    lang === "en" ? "Welcome back freebet on top match" : "Freebet retour sur match phare"
  );
  const [promoNote, setPromoNote] = useState<string>("");
  const [generating, setGenerating] = useState<boolean>(false);
  const [refreshingLive, setRefreshingLive] = useState<boolean>(false);
  const [nowMs, setNowMs] = useState<number | null>(null);

  const [matchesLoading, setMatchesLoading] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const formatDateTime = useCallback(
    (iso: string | null | undefined) => {
      if (!iso) return t("À confirmer", "TBD");
      const parsed = new Date(iso);
      if (Number.isNaN(parsed.getTime())) return iso;
      return parsed.toLocaleString(locale, {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      });
    },
    [locale, t]
  );

  const ensureMatchesLoaded = useCallback(
    async (activeSession: StoredSession, forceRefresh = false) => {
      const mktCacheKey = `campaigns-matches:${activeSession.tenant.slug}`;
      if (!forceRefresh) {
        const cachedMkt = getCache<CampaignMatchesCachePayload>(mktCacheKey);
        if (cachedMkt) {
          setMatches(cachedMkt.matches);
          setTotalMatchesCount(cachedMkt.totalMatchesCount);
          return;
        }
      }
      setMatchesLoading(true);
      try {
        const mktRes = await fetchMarketSnapshot(
          activeSession.tenant.slug,
          activeSession.token,
          2000
        );
        const loadedMatches = mktRes.matches ?? [];
        const total = mktRes.counts?.matches ?? loadedMatches.length;
        setMatches(loadedMatches);
        setTotalMatchesCount(total);
        setCache<CampaignMatchesCachePayload>(mktCacheKey, {
          matches: loadedMatches,
          totalMatchesCount: total,
        });
      } catch {
        // Silently preserve existing state if background match load fails.
      } finally {
        setMatchesLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    let cancelled = false;

    async function loadInitial() {
      if (!stored) return;
      await Promise.resolve();
      if (cancelled) return;

      const cacheKey = `campaigns:${stored.tenant.slug}`;
      const cached = getCache<CampaignsCachePayload>(cacheKey);
      if (cached) {
        setSession(stored);
        setCampaigns(cached.campaigns);
        setSummary(cached.summary);
        if (cached.campaigns.length > 0) {
          setSelectedId(cached.campaigns[0].campaign_id);
          setSmsDraft(
            cached.campaigns[0].sms_text ||
              cached.campaigns[0].brief?.sms_draft?.sms_text ||
              ""
          );
        } else {
          setActiveTab("new");
          void ensureMatchesLoaded(stored);
        }
        setLoading(false);
      }

      const cachedMkt = getCache<CampaignMatchesCachePayload>(
        `campaigns-matches:${stored.tenant.slug}`
      );
      if (cachedMkt) {
        setMatches(cachedMkt.matches);
        setTotalMatchesCount(cachedMkt.totalMatchesCount);
      }

      try {
        const [campRes, sumRes] = await Promise.all([
          fetchCampaigns(stored.tenant.slug, stored.token),
          fetchChurnSummary(stored.tenant.slug, stored.token).catch(() => null),
        ]);
        if (cancelled) return;

        setSession(stored);
        const list = campRes.campaigns ?? [];
        setCampaigns(list);
        setSummary(sumRes);
        setCache<CampaignsCachePayload>(cacheKey, {
          campaigns: list,
          summary: sumRes,
        });

        if (list.length > 0) {
          setSelectedId((prev) =>
            prev && list.some((c) => c.campaign_id === prev)
              ? prev
              : list[0].campaign_id
          );
          setSmsDraft((prev) =>
            prev
              ? prev
              : list[0].sms_text || list[0].brief?.sms_draft?.sms_text || ""
          );
        } else {
          setActiveTab("new");
          void ensureMatchesLoaded(stored);
        }
        setNowMs(Date.now());
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 401) {
          clearSession();
          router.replace("/login");
          return;
        }
        if (!cached) {
          setFeedback({
            type: "error",
            text:
              err instanceof Error
                ? err.message
                : t(
                    "Impossible de charger vos campagnes.",
                    "Unable to load your campaigns."
                  ),
          });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadInitial();

    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 30000);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [ensureMatchesLoaded, router, t]);

  const selected = useMemo(
    () => campaigns.find((c) => c.campaign_id === selectedId) ?? campaigns[0] ?? null,
    [campaigns, selectedId]
  );

  // Charge l'aperçu visuel de l'affiche PNG de la campagne active (avec nettoyage mémoire).
  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    async function loadPoster() {
      await Promise.resolve();
      if (!active) return;
      if (!session || !selected?.poster_path) {
        setPosterPreviewUrl(null);
        return;
      }
      const nextUrl = await fetchCampaignPosterUrl(
        session.tenant.slug,
        session.token,
        selected.campaign_id
      );
      if (!active) {
        if (nextUrl) window.URL.revokeObjectURL(nextUrl);
        return;
      }
      objectUrl = nextUrl;
      setPosterPreviewUrl(nextUrl);
    }
    void loadPoster();
    return () => {
      active = false;
      if (objectUrl) window.URL.revokeObjectURL(objectUrl);
    };
  }, [selected?.campaign_id, selected?.poster_path, session]);

  const liveMatches = useMemo(
    () => matches.filter((m) => m.match_status === "live"),
    [matches]
  );

  const filteredMatches = useMemo(() => {
    const q = matchQuery.trim().toLowerCase();
    if (!q) return matches;
    return matches.filter(
      (m) =>
        m.home_team.toLowerCase().includes(q) ||
        m.away_team.toLowerCase().includes(q) ||
        m.competition.toLowerCase().includes(q)
    );
  }, [matches, matchQuery]);

  const selectedMatchObj = useMemo(
    () => matches.find((m) => m.external_match_id === featuredMatchId) ?? null,
    [matches, featuredMatchId]
  );

  const personaOptions = useMemo(() => {
    const base = [
      {
        value: "ALL",
        label: t("Tous les joueurs à risque", "All at-risk players"),
      },
    ];
    const items = summary?.by_persona ?? [];
    for (const p of items) {
      base.push({
        value: p.persona,
        label: `${translatePersona(p.persona, lang)} (${p.critical_count + p.moderate_count})`,
      });
    }
    return base;
  }, [summary, lang, t]);

  const selectCampaign = (campaign: CampaignItem) => {
    setSelectedId(campaign.campaign_id);
    setSmsDraft(campaign.sms_text || campaign.brief?.sms_draft?.sms_text || "");
    setCopiedSms(false);
    setPlanTab("strategy");
  };

  const handleSwitchCampaignLang = (nextLang: "fr" | "en") => {
    setCampaignLang(nextLang);
    if (selectedLiveIdeaId) {
      const idea = LIVE_MARKETING_IDEAS.find((i) => i.id === selectedLiveIdeaId);
      if (idea) {
        setLever(nextLang === "en" ? idea.leverEn : idea.leverFr);
        setPromoNote(nextLang === "en" ? idea.promoEn : idea.promoFr);
        return;
      }
    }
    if (
      lever === "Freebet retour sur match phare" ||
      lever === "Welcome back freebet on top match"
    ) {
      setLever(
        nextLang === "en"
          ? "Welcome back freebet on top match"
          : "Freebet retour sur match phare"
      );
    }
  };

  const handleApplyLiveIdea = (idea: LiveIdea) => {
    setSelectedLiveIdeaId(idea.id);
    setLever(campaignLang === "en" ? idea.leverEn : idea.leverFr);
    setPromoNote(campaignLang === "en" ? idea.promoEn : idea.promoFr);
  };

  const handleRefreshLive = async () => {
    if (!session || refreshingLive) return;
    setRefreshingLive(true);
    setFeedback(null);
    try {
      await refreshSportsFeed(session.tenant.slug, session.token, "fast");
      const mktRes = await fetchMarketSnapshot(session.tenant.slug, session.token, 2000);
      const loaded = mktRes.matches ?? [];
      const total = mktRes.counts?.matches ?? loaded.length;
      setMatches(loaded);
      setTotalMatchesCount(total);
      setCache<CampaignMatchesCachePayload>(
        `campaigns-matches:${session.tenant.slug}`,
        { matches: loaded, totalMatchesCount: total }
      );
      invalidateCache(`matches:${session.tenant.slug}`);
      setNowMs(Date.now());
      const liveCount = loaded.filter((m) => m.match_status === "live").length;
      setFeedback({
        type: "success",
        text: t(
          `Direct actualisé : ${liveCount} match(s) en direct détecté(s) sur ${
            mktRes.counts?.matches ?? loaded.length
          }.`,
          `Live feed updated: ${liveCount} live match(es) detected out of ${
            mktRes.counts?.matches ?? loaded.length
          }.`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : t("Échec de l'actualisation du direct.", "Live refresh failed."),
      });
    } finally {
      setRefreshingLive(false);
    }
  };

  const handleSaveSms = async () => {
    if (!session || !selected || !smsDraft.trim()) return;
    setSavingSms(true);
    setFeedback(null);
    try {
      const updated = await updateCampaignSms(
        session.tenant.slug,
        session.token,
        selected.campaign_id,
        smsDraft
      );
      setCampaigns((prev) => {
        const nextList = prev.map((c) =>
          c.campaign_id === selected.campaign_id
            ? {
                ...c,
                sms_text: updated.sms_text,
                brief: {
                  ...c.brief,
                  sms_draft: {
                    ...c.brief.sms_draft,
                    sms_text: updated.sms_text,
                  },
                },
              }
            : c
        );
        setCache<CampaignsCachePayload>(`campaigns:${session.tenant.slug}`, {
          campaigns: nextList,
          summary,
        });
        return nextList;
      });
      invalidateCache(`emails:${session.tenant.slug}`);
      setFeedback({
        type: "success",
        text: t("SMS mis à jour et enregistré.", "SMS updated and saved."),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : t("Impossible d'enregistrer le SMS.", "Unable to save the SMS."),
      });
    } finally {
      setSavingSms(false);
    }
  };

  const handleCopySms = async () => {
    if (!smsDraft) return;
    try {
      await navigator.clipboard.writeText(smsDraft);
      setCopiedSms(true);
      window.setTimeout(() => setCopiedSms(false), 2200);
    } catch {
      setFeedback({
        type: "error",
        text: t(
          "Copie automatique bloquée par le navigateur.",
          "Clipboard access blocked by the browser."
        ),
      });
    }
  };

  const handleDownload = async (kind: "pdf" | "excel" | "poster") => {
    if (!session || !selected) return;
    setDownloadingKind(kind);
    setFeedback(null);
    try {
      const file = await downloadCampaignExport(
        session.tenant.slug,
        session.token,
        selected.campaign_id,
        kind
      );
      setFeedback({
        type: "success",
        text: t(`Téléchargement terminé : ${file}`, `Download completed: ${file}`),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : t("Erreur de téléchargement.", "Download error."),
      });
    } finally {
      setDownloadingKind(null);
    }
  };

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!session || generating) return;
    setGenerating(true);
    setFeedback(null);

    const effectiveMatchId =
      matchMode === "auto" ? undefined : featuredMatchId || undefined;

    try {
      const res = await generateCampaign(session.tenant.slug, session.token, {
        target_persona: targetPersona,
        risk_scope: riskScope,
        featured_match_id: effectiveMatchId,
        lever: lever.trim() || "Freebet retour",
        promo_note: promoNote.trim(),
        language: campaignLang,
        use_prod_fallback: true,
      });

      const newItem: CampaignItem = {
        campaign_id: res.campaign_id,
        title: res.brief.brief_title,
        target_segment: res.brief.target_segment,
        sms_text: res.brief.sms_draft.sms_text,
        sms_target_url: res.brief.sms_draft.target_url,
        pdf_path: res.pdf_path,
        excel_path: res.excel_path,
        poster_path: res.poster_path,
        exported_targets_count: res.exported_targets_count,
        model_used: res.model_used,
        brief: res.brief,
        kpi_meta: res.kpi_meta,
        created_at_utc: res.created_at_utc,
      };

      setCampaigns((prev) => {
        const nextList = [newItem, ...prev];
        setCache<CampaignsCachePayload>(`campaigns:${session.tenant.slug}`, {
          campaigns: nextList,
          summary,
        });
        return nextList;
      });
      invalidateCache(`emails:${session.tenant.slug}`);
      selectCampaign(newItem);
      setActiveTab("campaigns");
      setFeedback({
        type: "success",
        text: t(
          `Campagne générée (${res.exported_targets_count} joueurs ciblés).`,
          `Campaign generated (${res.exported_targets_count} targeted players).`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : t(
                "Erreur lors de la génération de la campagne.",
                "Error while generating the campaign."
              ),
      });
    } finally {
      setGenerating(false);
    }
  };

  if (loading || !session) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[#FCFBFA] text-slate-600 text-sm">
        <Loader2 className="h-5 w-5 animate-spin mr-2 text-[#DC2626]" />
        {t("Chargement des campagnes...", "Loading campaigns...")}
      </div>
    );
  }

  const smsCharCount = smsDraft.length;
  const smsSegments = computeSmsSegments(smsDraft);
  const hasPromoTag =
    smsDraft.includes("[Ajouter promo") || smsDraft.includes("[Add active promo");

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="w-full space-y-6">
        {/* En-tête de la page + Navigation 2 onglets (bouton unique Nouvelle campagne) */}
        <header className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200 pb-4">
          <div>
            <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
              {t("Campagnes IA & SMS", "AI & SMS Campaigns")}
            </h1>
            <p className="text-sm text-slate-500 mt-1">
              {t(
                "Préparez vos messages SMS, exploitez les matchs en direct et téléchargez vos plans PDF / Excel.",
                "Craft SMS drafts, highlight live matches, and download PDF / Excel action plans."
              )}
            </p>
          </div>

          <div className="inline-flex rounded-xl bg-slate-100 p-1 border border-slate-200 self-start sm:self-auto">
            <button
              type="button"
              onClick={() => setActiveTab("campaigns")}
              className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all ${
                activeTab === "campaigns"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <MessageSquare className="h-3.5 w-3.5" />
              {t("Mes campagnes", "My campaigns")}
              {campaigns.length > 0 && (
                <span className="ml-0.5 rounded-full bg-slate-200 px-1.5 py-0.5 text-[10px] font-bold text-slate-700">
                  {campaigns.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => {
                setActiveTab("new");
                if (session) void ensureMatchesLoaded(session);
              }}
              className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-xs font-semibold transition-all ${
                activeTab === "new"
                  ? "bg-slate-900 text-white shadow-sm"
                  : "text-slate-700 hover:text-slate-900"
              }`}
            >
              <Plus className="h-3.5 w-3.5" />
              {t("Nouvelle campagne", "New campaign")}
            </button>
          </div>
        </header>

        {/* Feedback global */}
        {feedback && (
          <div
            className={`rounded-xl border px-4 py-3 text-sm flex items-center justify-between gap-3 ${
              feedback.type === "success"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : "border-rose-200 bg-rose-50 text-rose-800"
            }`}
          >
            <span>{feedback.text}</span>
            <button
              type="button"
              onClick={() => setFeedback(null)}
              className="text-xs font-semibold underline shrink-0"
            >
              {t("Fermer", "Dismiss")}
            </button>
          </div>
        )}

        {/* ONGLET 1 : MES CAMPAGNES (1 bannière compacte + 2 colonnes) */}
        {activeTab === "campaigns" && (
          <>
            {!selected ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center space-y-3">
                <Sparkles className="h-8 w-8 mx-auto text-[#DC2626]" />
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  {t("Aucune campagne générée", "No campaign generated yet")}
                </h2>
                <p className="text-sm text-slate-500 max-w-md mx-auto">
                  {t(
                    "Lancez votre première campagne IA pour obtenir le SMS prêt à copier, les matchs recommandés et la liste Excel des joueurs à contacter.",
                    "Generate your first AI campaign to get a ready-to-copy SMS, featured matches, and an Excel target sheet."
                  )}
                </p>
                <button
                  type="button"
                  onClick={() => setActiveTab("new")}
                  className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
                >
                  <Plus className="h-4 w-4" />
                  {t("Créer ma première campagne", "Create my first campaign")}
                </button>
              </div>
            ) : (
              <div className="space-y-6">
                {/* 1. BANNIÈRE COMPACTE DU HAUT */}
                <section className="py-1">
                  <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
                    <div className="space-y-2.5 min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2.5">
                        <label htmlFor="campaign-selector" className="sr-only">
                          {t("Sélectionner une campagne", "Select a campaign")}
                        </label>
                        <select
                          id="campaign-selector"
                          value={selected.campaign_id}
                          onChange={(e) => {
                            const found = campaigns.find(
                              (c) => c.campaign_id === e.target.value
                            );
                            if (found) selectCampaign(found);
                          }}
                          className="w-full sm:w-[460px] lg:w-[580px] max-w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs sm:text-sm font-semibold text-slate-800 truncate focus:outline-none focus:ring-2 focus:ring-slate-900"
                        >
                          {campaigns.map((c) => (
                            <option key={c.campaign_id} value={c.campaign_id}>
                              {c.title} · {formatDateTime(c.created_at_utc)}
                            </option>
                          ))}
                        </select>

                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
                          <Users className="h-3 w-3" />
                          {selected.brief.eligible_critical_players}{" "}
                          {t("joueurs ciblés", "targeted players")}
                        </span>

                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
                          <ShieldCheck className="h-3 w-3" />
                          {selected.brief.responsible_gambling_excluded_count}{" "}
                          {t("protégés exclus", "protected excluded")}
                        </span>
                      </div>

                      <div>
                        <h2 className="font-serif text-xl font-semibold text-[#121215] leading-snug">
                          {selected.brief.brief_title}
                        </h2>
                        <p className="text-xs text-slate-500 mt-0.5">
                          <span className="font-semibold text-slate-700">
                            {t("Public :", "Audience:")}
                          </span>{" "}
                          {selected.brief.target_segment} ·{" "}
                          <span className="font-semibold text-slate-700">
                            {t("Levier :", "Lever:")}
                          </span>{" "}
                          {selected.brief.recommended_lever}
                        </p>
                      </div>
                    </div>

                    {/* Boutons PDF & Excel alignés à droite */}
                    <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                      <button
                        type="button"
                        onClick={() => handleDownload("pdf")}
                        disabled={downloadingKind !== null}
                        className="inline-flex items-center gap-2 rounded-xl bg-[#DC2626] px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-[#B91C1C] disabled:opacity-60 transition-colors"
                      >
                        {downloadingKind === "pdf" ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileText className="h-3.5 w-3.5" />
                        )}
                        {t("Télécharger PDF", "Download PDF")}
                      </button>

                      <button
                        type="button"
                        onClick={() => handleDownload("excel")}
                        disabled={downloadingKind !== null}
                        className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-60 transition-colors"
                      >
                        {downloadingKind === "excel" ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <FileSpreadsheet className="h-3.5 w-3.5" />
                        )}
                        {t("Télécharger Excel", "Download Excel")}
                      </button>

                      {selected.poster_path && (
                        <button
                          type="button"
                          onClick={() => handleDownload("poster")}
                          disabled={downloadingKind !== null}
                          className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-xs font-semibold text-slate-900 shadow-sm hover:bg-slate-50 disabled:opacity-60 transition-colors"
                        >
                          {downloadingKind === "poster" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <ImageIcon className="h-3.5 w-3.5 text-[#DC2626]" />
                          )}
                          {t("Télécharger Affiche", "Download Poster")}
                        </button>
                      )}
                    </div>
                  </div>
                </section>

                {/* Aperçu visuel de l'affiche générée automatiquement pour la campagne */}
                {posterPreviewUrl && (
                  <section className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5 shadow-sm">
                    <div className="mb-3 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <ImageIcon className="h-4 w-4 text-[#DC2626]" />
                        <h3 className="text-sm font-bold text-slate-900">
                          {t(
                            "Affiche visuelle générée pour cette campagne",
                            "Generated campaign poster"
                          )}
                        </h3>
                      </div>
                      <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600">
                        {posterDims && posterDims.url === posterPreviewUrl
                          ? `${posterDims.w} × ${posterDims.h} · PNG`
                          : "PNG · HD"}
                      </span>
                    </div>
                    <div className="flex justify-center overflow-hidden rounded-xl border border-slate-200 bg-slate-950 p-3 sm:p-5">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={posterPreviewUrl}
                        alt={selected.brief.brief_title}
                        onLoad={(e) =>
                          setPosterDims({
                            url: posterPreviewUrl,
                            w: e.currentTarget.naturalWidth,
                            h: e.currentTarget.naturalHeight,
                          })
                        }
                        className="max-h-[580px] w-auto max-w-full rounded-lg object-contain shadow-lg"
                      />
                    </div>
                  </section>
                )}

                {/* 2. GRILLE 2 COLONNES : GAUCHE = ESPACE SMS, DROITE = PLAN D'ACTION (3 ONGLETS) */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
                  <CampaignSmsPanel
                    brandName={session.tenant.name}
                    smsDraft={smsDraft}
                    smsCharCount={smsCharCount}
                    smsSegments={smsSegments}
                    hasPromoTag={hasPromoTag}
                    savingSms={savingSms}
                    copiedSms={copiedSms}
                    onChangeSms={setSmsDraft}
                    onSaveSms={() => void handleSaveSms()}
                    onCopySms={() => void handleCopySms()}
                  />

                  <CampaignActionPlanTabs
                    campaign={selected}
                    planTab={planTab}
                    formatDateTime={formatDateTime}
                    onChangePlanTab={setPlanTab}
                  />
                </div>
              </div>
            )}
          </>
        )}

        {/* ONGLET 2 : NOUVELLE CAMPAGNE IA */}
        {activeTab === "new" && (
          <NewCampaignForm
            targetPersona={targetPersona}
            riskScope={riskScope}
            personaOptions={personaOptions}
            matchMode={matchMode}
            featuredMatchId={featuredMatchId}
            matchQuery={matchQuery}
            filteredMatches={filteredMatches}
            liveMatches={liveMatches}
            totalMatchesCount={totalMatchesCount}
            matchesLoading={matchesLoading}
            selectedMatchObj={selectedMatchObj}
            refreshingLive={refreshingLive}
            nowMs={nowMs}
            campaignLang={campaignLang}
            selectedLiveIdeaId={selectedLiveIdeaId}
            lever={lever}
            promoNote={promoNote}
            generating={generating}
            formatDateTime={formatDateTime}
            onChangeTargetPersona={setTargetPersona}
            onChangeRiskScope={setRiskScope}
            onChangeMatchMode={setMatchMode}
            onChangeFeaturedMatchId={setFeaturedMatchId}
            onChangeMatchQuery={setMatchQuery}
            onRefreshLive={() => void handleRefreshLive()}
            onApplyLiveIdea={handleApplyLiveIdea}
            onSwitchCampaignLang={handleSwitchCampaignLang}
            onChangeLever={(value) => {
              setLever(value);
              setSelectedLiveIdeaId("");
            }}
            onChangePromoNote={setPromoNote}
            onSubmit={(e) => void handleGenerate(e)}
          />
        )}
      </div>
    </AppShell>
  );
}
