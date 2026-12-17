"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  FileSpreadsheet,
  FileText,
  Languages,
  Loader2,
  MessageSquare,
  Plus,
  Radio,
  RefreshCw,
  Save,
  Search,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Target,
  TrendingUp,
  Trophy,
  Users,
  Wallet,
  Zap,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  downloadCampaignExport,
  fetchCampaigns,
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
type PlanTab = "strategy" | "team" | "security";
type MatchMode = "auto" | "live" | "pick";

interface LiveIdea {
  id: string;
  titleFr: string;
  titleEn: string;
  descFr: string;
  descEn: string;
  leverFr: string;
  leverEn: string;
  promoFr: string;
  promoEn: string;
}

const LIVE_MARKETING_IDEAS: LiveIdea[] = [
  {
    id: "live-flash",
    titleFr: "Pari Flash Live (cotes en direct)",
    titleEn: "Live Flash Bet (in-play odds)",
    descFr: "Captez l'émotion du direct avec une mise rapide avant la fin de la mi-temps.",
    descEn: "Capture live excitement with a fast stake before half-time.",
    leverFr: "Pari Flash Live sur les cotes en direct (+10 % gains ou mise offerte)",
    leverEn: "In-play Live Flash bet on live odds (+10% winnings or free stake)",
    promoFr: "Bonus Live 100% jusqu'à 5 $ sur le match en cours",
    promoEn: "100% Live Bonus up to $5 on the ongoing match",
  },
  {
    id: "live-urgency",
    titleFr: "Urgence fin de match (2e mi-temps)",
    titleEn: "End-of-match urgency (2nd half)",
    descFr: "Jouez sur le suspense des dernières minutes pour réactiver les joueurs hésitants.",
    descEn: "Leverage final-minute suspense to reactivate hesitant players.",
    leverFr: "Action urgence 2e mi-temps : score serré à saisir maintenant",
    leverEn: "2nd half urgency play: tight score to bet on right now",
    promoFr: "Cashback Live 25 % si le pari fin de match perd",
    promoEn: "25% Live Cashback if your late-match bet loses",
  },
  {
    id: "live-vip",
    titleFr: "Cash-Out & Bonus dépôt instantané",
    titleEn: "Cash-Out & Instant Deposit Bonus",
    descFr: "Rassurez les joueurs sensibles aux paiements avec un dépôt mobile fluide.",
    descEn: "Reassure payment-sensitive players with frictionless mobile deposit.",
    leverFr: "Dépôt Mobile Money instantané + suivi Cash-Out en direct",
    leverEn: "Instant Mobile Money deposit + live Cash-Out control",
    promoFr: "Frais dépôt offerts + ticket Live sécurisé",
    promoEn: "Zero deposit fees + protected Live bet ticket",
  },
];

function computeSmsSegments(text: string): number {
  const len = text.length;
  if (len === 0) return 0;
  if (len <= 160) return 1;
  if (len <= 306) return 2;
  return Math.ceil(len / 153);
}

function getLiveElapsed(match: MarketMatch, nowMs: number | null): number | null {
  if (match.match_status !== "live") return null;
  if (nowMs !== null && match.kickoff_at_utc) {
    const kickoff = Date.parse(match.kickoff_at_utc);
    if (!Number.isNaN(kickoff) && kickoff <= nowMs) {
      return Math.max(1, Math.floor((nowMs - kickoff) / 60000));
    }
  }
  return typeof match.elapsed_minutes_est === "number" ? match.elapsed_minutes_est : null;
}

export default function CampaignsPage() {
  const router = useRouter();
  const { lang, isEn, locale, t } = useLanguage();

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
  const [downloadingKind, setDownloadingKind] = useState<"pdf" | "excel" | null>(null);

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

  const handleDownload = async (kind: "pdf" | "excel") => {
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
                    </div>
                  </div>
                </section>

                {/* 2. GRILLE 2 COLONNES : GAUCHE = ESPACE SMS, DROITE = PLAN D'ACTION (3 ONGLETS) */}
                <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
                  {/* COLONNE GAUCHE : ESPACE SMS + APERÇU TÉLÉPHONE */}
                  <section className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-rose-50 text-[#DC2626]">
                          <Smartphone className="h-4 w-4" />
                        </span>
                        <div>
                          <h3 className="text-sm font-bold text-slate-900">
                            {t("Espace SMS prêt à envoyer", "Ready-to-send SMS Space")}
                          </h3>
                          <p className="text-[11px] text-slate-500">
                            {t(
                              "Aperçu direct + édition avant copie",
                              "Live mobile preview + edit before copy"
                            )}
                          </p>
                        </div>
                      </div>
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                          smsSegments <= 1
                            ? "bg-emerald-50 text-emerald-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {smsCharCount} / 160 car. · {smsSegments} SMS
                      </span>
                    </div>

                    {/* Aperçu réaliste téléphone mobile */}
                    <div className="rounded-2xl border border-slate-200 bg-slate-100/80 overflow-hidden">
                      <div className="bg-slate-900 px-3.5 py-2 flex items-center justify-between text-white">
                        <div className="flex items-center gap-2">
                          <span className="h-2 w-2 rounded-full bg-emerald-400" />
                          <span className="text-xs font-semibold tracking-wide">
                            {session.tenant.name}
                          </span>
                        </div>
                        <span className="text-[10px] text-slate-400">
                          {t("Aperçu mobile", "Mobile preview")}
                        </span>
                      </div>
                      <div className="p-3.5">
                        <div className="rounded-2xl rounded-tl-sm bg-white border border-slate-200 px-3.5 py-3 shadow-xs">
                          <p className="text-xs sm:text-[13px] text-slate-800 whitespace-pre-wrap leading-relaxed">
                            {smsDraft || t("(SMS vide)", "(Empty SMS)")}
                          </p>
                        </div>
                      </div>
                    </div>

                    {hasPromoTag && (
                      <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 flex items-start gap-2">
                        <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                        <span>
                          {t(
                            "Pensez à remplacer la balise promo entre crochets par votre offre active avant envoi.",
                            "Remember to replace the bracketed promo placeholder with your active offer before sending."
                          )}
                        </span>
                      </div>
                    )}

                    {/* Zone d'édition */}
                    <div>
                      <label
                        htmlFor="sms-editor"
                        className="block text-xs font-semibold text-slate-700 mb-1.5"
                      >
                        {t(
                          "Modifier le texte du SMS",
                          "Edit SMS message text"
                        )}
                      </label>
                      <textarea
                        id="sms-editor"
                        rows={4}
                        value={smsDraft}
                        onChange={(e) => setSmsDraft(e.target.value)}
                        className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3 py-2.5 text-sm text-slate-800 focus:border-slate-900 focus:bg-white focus:outline-none"
                      />
                    </div>

                    <div className="flex items-center gap-2.5">
                      <button
                        type="button"
                        onClick={handleSaveSms}
                        disabled={savingSms || !smsDraft.trim()}
                        className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
                      >
                        {savingSms ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Save className="h-3.5 w-3.5" />
                        )}
                        {t("Enregistrer", "Save")}
                      </button>

                      <button
                        type="button"
                        onClick={handleCopySms}
                        className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-slate-800"
                      >
                        {copiedSms ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-emerald-400" />
                            {t("SMS copié !", "SMS copied!")}
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            {t("Copier le SMS", "Copy SMS")}
                          </>
                        )}
                      </button>
                    </div>
                  </section>

                  {/* COLONNE DROITE : PLAN D'ACTION EN 3 ONGLETS */}
                  <section className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white shadow-sm overflow-hidden">
                    <div className="border-b border-slate-200 bg-slate-50/70 px-4 pt-3 flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => setPlanTab("strategy")}
                        className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
                          planTab === "strategy"
                            ? "border-[#DC2626] bg-white text-slate-900"
                            : "border-transparent text-slate-500 hover:text-slate-800"
                        }`}
                      >
                        <Trophy className="h-3.5 w-3.5" />
                        {t("Objectif & Matchs", "Objective & Matches")}
                      </button>

                      <button
                        type="button"
                        onClick={() => setPlanTab("team")}
                        className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
                          planTab === "team"
                            ? "border-[#DC2626] bg-white text-slate-900"
                            : "border-transparent text-slate-500 hover:text-slate-800"
                        }`}
                      >
                        <Target className="h-3.5 w-3.5" />
                        {t("Étapes équipe", "Team Steps")}
                      </button>

                      <button
                        type="button"
                        onClick={() => setPlanTab("security")}
                        className={`inline-flex items-center gap-1.5 rounded-t-xl px-3.5 py-2.5 text-xs font-semibold border-b-2 transition-colors ${
                          planTab === "security"
                            ? "border-[#DC2626] bg-white text-slate-900"
                            : "border-transparent text-slate-500 hover:text-slate-800"
                        }`}
                      >
                        <ShieldCheck className="h-3.5 w-3.5" />
                        {t("Sécurité & Paiements", "Safety & Payments")}
                      </button>
                    </div>

                    <div className="p-5 sm:p-6 space-y-6">
                      {planTab === "strategy" && (
                        <>
                          <div>
                            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                              {t("Objectif stratégique", "Strategic objective")}
                            </h3>
                            <p className="text-sm text-slate-700 leading-relaxed bg-[#FCFBFA] rounded-xl border border-slate-200/80 p-3.5">
                              {selected.brief.campaign_objective}
                            </p>
                          </div>

                          {selected.brief.mechanics?.length > 0 && (
                            <div>
                              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                                {t(
                                  "Mécaniques recommandées",
                                  "Recommended mechanics"
                                )}
                              </h3>
                              <ul className="space-y-2">
                                {selected.brief.mechanics.map((item, idx) => (
                                  <li
                                    key={idx}
                                    className="flex items-start gap-2.5 text-sm text-slate-700"
                                  >
                                    <Sparkles className="h-4 w-4 text-[#DC2626] shrink-0 mt-0.5" />
                                    <span>{item}</span>
                                  </li>
                                ))}
                              </ul>
                            </div>
                          )}

                          <div>
                            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2.5">
                              {t(
                                "Affiches sportives sélectionnées",
                                "Featured sports matches"
                              )}
                            </h3>
                            <div className="grid grid-cols-1 gap-3">
                              {selected.brief.featured_matches.map((fm, idx) => (
                                <div
                                  key={idx}
                                  className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3.5 space-y-1.5"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <span className="text-sm font-bold text-slate-900">
                                      {fm.match_label}
                                    </span>
                                    <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                                      {fm.competition}
                                    </span>
                                  </div>
                                  <p className="text-xs text-slate-600">
                                    <span className="font-semibold text-slate-700">
                                      {t("Angle :", "Angle:")}
                                    </span>{" "}
                                    {fm.suggested_odds_angle} ·{" "}
                                    <span className="text-slate-500">
                                      {formatDateTime(fm.kickoff_time_utc)}
                                    </span>
                                  </p>
                                  <p className="text-xs text-slate-500 italic">
                                    {fm.campaign_hook}
                                  </p>
                                </div>
                              ))}
                            </div>
                          </div>
                        </>
                      )}

                      {planTab === "team" && (
                        <>
                          <div>
                            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-3">
                              {t(
                                "Plan d'action opérationnel (CRM)",
                                "Operational CRM checklist"
                              )}
                            </h3>
                            <ol className="space-y-2.5">
                              {selected.brief.operational_instructions.map(
                                (step, idx) => (
                                  <li
                                    key={idx}
                                    className="flex items-start gap-3 rounded-xl border border-slate-200 bg-[#FCFBFA] p-3 text-sm text-slate-700"
                                  >
                                    <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
                                      {idx + 1}
                                    </span>
                                    <span className="leading-relaxed">{step}</span>
                                  </li>
                                )
                              )}
                            </ol>
                          </div>

                          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
                            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-600">
                              <TrendingUp className="h-4 w-4 text-[#DC2626]" />
                              {t("Indicateurs de suivi (KPIs)", "Success KPIs")}
                            </div>
                            <p className="text-sm font-semibold text-slate-900">
                              {selected.brief.kpis.primary_metric}{" "}
                              <span className="font-normal text-slate-500">
                                ({t("Horizon", "Horizon")}:{" "}
                                {selected.brief.kpis.target_horizon_days}{" "}
                                {t("jours", "days")})
                              </span>
                            </p>
                            {selected.brief.kpis.success_criteria?.length > 0 && (
                              <ul className="space-y-1 pt-1">
                                {selected.brief.kpis.success_criteria.map(
                                  (crit, idx) => (
                                    <li
                                      key={idx}
                                      className="text-xs text-slate-600 flex items-center gap-2"
                                    >
                                      <Check className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                                      <span>{crit}</span>
                                    </li>
                                  )
                                )}
                              </ul>
                            )}
                          </div>
                        </>
                      )}

                      {planTab === "security" && (
                        <>
                          <div>
                            <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
                              <ShieldCheck className="h-4 w-4 text-emerald-600" />
                              {t(
                                "Conformité Jeu Responsable (Hors RG)",
                                "Responsible Gambling & Guardrails"
                              )}
                            </h3>
                            <ul className="space-y-2">
                              {selected.brief.compliance_guardrails.map(
                                (rule, idx) => (
                                  <li
                                    key={idx}
                                    className="rounded-xl border border-emerald-200/80 bg-emerald-50/50 p-3 text-sm text-slate-700"
                                  >
                                    {rule}
                                  </li>
                                )
                              )}
                            </ul>
                          </div>

                          <div>
                            <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-slate-500 mb-3">
                              <Wallet className="h-4 w-4 text-[#DC2626]" />
                              {t(
                                "Intégration paiements locaux",
                                "Local payment integration"
                              )}
                            </h3>
                            <ul className="space-y-2">
                              {selected.brief.local_payment_integration.map(
                                (pay, idx) => (
                                  <li
                                    key={idx}
                                    className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3 text-sm text-slate-700"
                                  >
                                    {pay}
                                  </li>
                                )
                              )}
                            </ul>
                          </div>
                        </>
                      )}
                    </div>
                  </section>
                </div>
              </div>
            )}
          </>
        )}

        {/* ONGLET 2 : NOUVELLE CAMPAGNE IA */}
        {activeTab === "new" && (
          <form
            onSubmit={handleGenerate}
            className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-7 shadow-sm space-y-6"
          >
            {/* ÉTAPE 1 : PUBLIC & NIVEAU DE RISQUE */}
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
                  1
                </span>
                <h2 className="text-sm font-bold text-slate-900">
                  {t(
                    "Choisir le public et le niveau de risque",
                    "Choose audience & churn risk scope"
                  )}
                </h2>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label
                    htmlFor="persona-select"
                    className="block text-xs font-semibold text-slate-700 mb-1.5"
                  >
                    {t("Catégorie de joueurs", "Player segment")}
                  </label>
                  <select
                    id="persona-select"
                    value={targetPersona}
                    onChange={(e) => setTargetPersona(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
                  >
                    {personaOptions.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <span className="block text-xs font-semibold text-slate-700 mb-1.5">
                    {t("Urgence de départ", "Churn urgency")}
                  </span>
                  <div className="grid grid-cols-3 gap-2">
                    {[
                      {
                        value: "at_risk" as const,
                        label: t("Tous à risque", "All at-risk"),
                      },
                      {
                        value: "Critique" as const,
                        label: t("Départs urgents", "Urgent churn"),
                      },
                      {
                        value: "Modéré" as const,
                        label: t("À surveiller", "To watch"),
                      },
                    ].map((scope) => (
                      <button
                        key={scope.value}
                        type="button"
                        onClick={() => setRiskScope(scope.value)}
                        className={`rounded-xl border px-2.5 py-2.5 text-xs font-semibold transition-all ${
                          riskScope === scope.value
                            ? "border-slate-900 bg-slate-900 text-white"
                            : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        {scope.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </div>

            <hr className="border-slate-200" />

            {/* ÉTAPE 2 : MATCH & MODE EN DIRECT */}
            <div className="space-y-4">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2">
                  <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
                    2
                  </span>
                  <h2 className="text-sm font-bold text-slate-900">
                    {t(
                      "Mettre en avant un match ou le Direct (The ODDS API)",
                      "Highlight a match or Live event (The ODDS API)"
                    )}
                  </h2>
                </div>
                <span className="text-xs font-medium text-slate-500">
                  {matchesLoading ? (
                    <span className="inline-flex items-center gap-1">
                      <Loader2 className="h-3 w-3 animate-spin" />
                      {t("Chargement des matchs...", "Loading matches...")}
                    </span>
                  ) : (
                    <>
                      {totalMatchesCount}{" "}
                      {t("matchs synchronisés ·", "synced matches ·")}{" "}
                      <strong className="text-[#DC2626]">
                        {liveMatches.length} {t("en direct", "live")}
                      </strong>
                    </>
                  )}
                </span>
              </div>

              {/* 3 boutons de mode */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <button
                  type="button"
                  onClick={() => {
                    setMatchMode("auto");
                    setFeaturedMatchId("");
                  }}
                  className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
                    matchMode === "auto"
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-bold">
                    <Sparkles className="h-3.5 w-3.5" />
                    {t("Choix automatique (IA)", "Automatic choice (AI)")}
                  </div>
                  <p
                    className={`text-[11px] mt-1 ${
                      matchMode === "auto" ? "text-slate-300" : "text-slate-500"
                    }`}
                  >
                    {t(
                      "L'IA sélectionne les meilleures affiches du jour.",
                      "AI picks top matches from the live feed."
                    )}
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setMatchMode("live")}
                  className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
                    matchMode === "live"
                      ? "border-[#DC2626] bg-[#DC2626] text-white"
                      : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-rose-50/60"
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-bold">
                    <Radio className="h-3.5 w-3.5 animate-pulse" />
                    {t(
                      `Matchs EN DIRECT (${liveMatches.length})`,
                      `LIVE Matches (${liveMatches.length})`
                    )}
                  </div>
                  <p
                    className={`text-[11px] mt-1 ${
                      matchMode === "live" ? "text-rose-100" : "text-slate-500"
                    }`}
                  >
                    {t(
                      "Mettre en avant le direct + idées flash à exploiter.",
                      "Highlight in-play action + flash ideas."
                    )}
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setMatchMode("pick")}
                  className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
                    matchMode === "pick"
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-bold">
                    <Search className="h-3.5 w-3.5" />
                    {t(
                      `Choisir un match (${totalMatchesCount} dispo)`,
                      `Pick a match (${totalMatchesCount} avail.)`
                    )}
                  </div>
                  <p
                    className={`text-[11px] mt-1 ${
                      matchMode === "pick" ? "text-slate-300" : "text-slate-500"
                    }`}
                  >
                    {t(
                      "Rechercher parmi tous les matchs synchronisés.",
                      "Search across every synced match."
                    )}
                  </p>
                </button>
              </div>

              {/* PANNEAU MODE EN DIRECT */}
              {matchMode === "live" && (
                <div className="rounded-2xl border border-rose-200 bg-rose-50/40 p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="inline-flex h-2.5 w-2.5 rounded-full bg-[#DC2626] animate-pulse" />
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-900">
                        {t(
                          "Matchs actuellement en direct",
                          "Matches currently LIVE"
                        )}
                      </h3>
                    </div>
                    <button
                      type="button"
                      onClick={handleRefreshLive}
                      disabled={refreshingLive}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 ${
                          refreshingLive ? "animate-spin" : ""
                        }`}
                      />
                      {t("Vérifier le direct", "Refresh Live")}
                    </button>
                  </div>

                  {liveMatches.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-rose-300 bg-white p-4 text-xs text-slate-600 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                      <span>
                        {t(
                          "Aucun match en direct détecté à cette minute. Actualisez le direct ou choisissez parmi tous les matchs à venir.",
                          "No live matches detected right now. Refresh the live feed or pick from upcoming matches."
                        )}
                      </span>
                      <button
                        type="button"
                        onClick={() => setMatchMode("pick")}
                        className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white shrink-0"
                      >
                        {t(
                          `Voir les ${totalMatchesCount} matchs`,
                          `Browse ${totalMatchesCount} matches`
                        )}
                      </button>
                    </div>
                  ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-60 overflow-y-auto pr-1">
                      {liveMatches.map((m) => {
                        const isPicked = featuredMatchId === m.external_match_id;
                        const elapsed = getLiveElapsed(m, nowMs);
                        return (
                          <button
                            key={m.external_match_id}
                            type="button"
                            onClick={() =>
                              setFeaturedMatchId(
                                isPicked ? "" : m.external_match_id
                              )
                            }
                            className={`rounded-xl border p-3 text-left transition-all ${
                              isPicked
                                ? "border-[#DC2626] bg-white ring-2 ring-[#DC2626]/20"
                                : "border-slate-200 bg-white hover:border-slate-300"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2 text-[11px]">
                              <span className="font-semibold text-slate-500 truncate">
                                {m.competition}
                              </span>
                              <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 font-bold text-[#DC2626] shrink-0">
                                ● LIVE {elapsed ? `~${elapsed}'` : ""}
                              </span>
                            </div>
                            <p className="text-xs font-bold text-slate-900 mt-1">
                              {m.home_team} vs {m.away_team}
                            </p>
                            <div className="flex items-center justify-between mt-1.5 text-[11px] text-slate-600">
                              <span>
                                {m.odds["1"] ?? "—"} / {m.odds.X ?? "—"} /{" "}
                                {m.odds["2"] ?? "—"}
                              </span>
                              {m.live_score &&
                                m.live_score.home !== null &&
                                m.live_score.away !== null && (
                                  <span className="rounded bg-slate-900 px-1.5 py-0.5 font-bold text-white">
                                    {m.live_score.home} - {m.live_score.away}
                                  </span>
                                )}
                            </div>
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {/* Idées marketing à exploiter avec le Direct */}
                  <div className="space-y-2 pt-1">
                    <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
                      <Zap className="h-3.5 w-3.5 text-[#DC2626]" />
                      {t(
                        "Idées prêtes à cliquer pour exploiter le Direct :",
                        "One-click ideas to exploit Live matches:"
                      )}
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                      {LIVE_MARKETING_IDEAS.map((idea) => {
                        const activeIdea = selectedLiveIdeaId === idea.id;
                        return (
                          <button
                            key={idea.id}
                            type="button"
                            onClick={() => handleApplyLiveIdea(idea)}
                            className={`rounded-xl border p-3 text-left transition-all ${
                              activeIdea
                                ? "border-slate-900 bg-slate-900 text-white"
                                : "border-slate-200 bg-white text-slate-800 hover:border-slate-400"
                            }`}
                          >
                            <p className="text-xs font-bold">
                              {campaignLang === "en" || isEn
                                ? idea.titleEn
                                : idea.titleFr}
                            </p>
                            <p
                              className={`text-[11px] mt-1 leading-snug ${
                                activeIdea ? "text-slate-300" : "text-slate-500"
                              }`}
                            >
                              {campaignLang === "en" || isEn
                                ? idea.descEn
                                : idea.descFr}
                            </p>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              )}

              {/* PANNEAU RECHERCHE TOUS LES MATCHS */}
              {matchMode === "pick" && (
                <div className="rounded-2xl border border-slate-200 bg-[#FCFBFA] p-4 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
                    <div className="relative flex-1">
                      <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        value={matchQuery}
                        onChange={(e) => setMatchQuery(e.target.value)}
                        placeholder={t(
                          `Rechercher équipe ou ligue parmi ${totalMatchesCount} matchs...`,
                          `Search team or league across ${totalMatchesCount} matches...`
                        )}
                        className="w-full rounded-xl border border-slate-300 bg-white pl-9 pr-3 py-2 text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
                      />
                    </div>
                    <span className="text-[11px] text-slate-500 shrink-0">
                      {filteredMatches.length} / {totalMatchesCount}{" "}
                      {t("matchs", "matches")}
                    </span>
                  </div>

                  {selectedMatchObj && (
                    <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 flex items-center justify-between gap-2">
                      <span>
                        <strong>{t("Sélectionné :", "Selected:")}</strong>{" "}
                        {selectedMatchObj.home_team} vs{" "}
                        {selectedMatchObj.away_team} ({selectedMatchObj.competition})
                      </span>
                      <button
                        type="button"
                        onClick={() => setFeaturedMatchId("")}
                        className="font-semibold underline"
                      >
                        {t("Retirer", "Clear")}
                      </button>
                    </div>
                  )}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-64 overflow-y-auto pr-1">
                    {filteredMatches.slice(0, 80).map((m) => {
                      const isPicked = featuredMatchId === m.external_match_id;
                      return (
                        <button
                          key={m.external_match_id}
                          type="button"
                          onClick={() =>
                            setFeaturedMatchId(
                              isPicked ? "" : m.external_match_id
                            )
                          }
                          className={`rounded-xl border p-2.5 text-left transition-all ${
                            isPicked
                              ? "border-slate-900 bg-slate-900 text-white"
                              : "border-slate-200 bg-white text-slate-800 hover:border-slate-300"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 text-[11px]">
                            <span
                              className={`truncate ${
                                isPicked ? "text-slate-300" : "text-slate-500"
                              }`}
                            >
                              {m.competition}
                            </span>
                            {m.match_status === "live" ? (
                              <span className="rounded-full bg-[#DC2626] px-1.5 py-0.5 text-[10px] font-bold text-white">
                                LIVE
                              </span>
                            ) : (
                              <span
                                className={`shrink-0 ${
                                  isPicked ? "text-slate-300" : "text-slate-400"
                                }`}
                              >
                                {formatDateTime(m.kickoff_at_utc)}
                              </span>
                            )}
                          </div>
                          <p className="text-xs font-bold mt-0.5 truncate">
                            {m.home_team} vs {m.away_team}
                          </p>
                          <p
                            className={`text-[11px] mt-0.5 ${
                              isPicked ? "text-slate-300" : "text-slate-500"
                            }`}
                          >
                            1: {m.odds["1"] ?? "—"} · X: {m.odds.X ?? "—"} · 2:{" "}
                            {m.odds["2"] ?? "—"}
                          </p>
                        </button>
                      );
                    })}
                  </div>
                  {filteredMatches.length > 80 && (
                    <p className="text-[11px] text-slate-500">
                      {t(
                        "Affichage limité aux 80 premiers résultats — précisez votre recherche ci-dessus.",
                        "Showing first 80 matches — narrow your search above."
                      )}
                    </p>
                  )}
                </div>
              )}
            </div>

            <hr className="border-slate-200" />

            {/* ÉTAPE 3 : LANGUE DE LA CAMPAGNE + OFFRE MARKETING */}
            <div className="space-y-4">
              <div className="flex items-center gap-2">
                <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
                  3
                </span>
                <h2 className="text-sm font-bold text-slate-900">
                  {t(
                    "Choisir la langue de la campagne et l'offre",
                    "Choose campaign language & marketing offer"
                  )}
                </h2>
              </div>

              {/* Sélecteur dédié langue de génération de la campagne */}
              <div className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3.5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <Languages className="h-4 w-4 text-[#DC2626] shrink-0" />
                  <div>
                    <p className="text-xs font-bold text-slate-900">
                      {t(
                        "Langue de rédaction (IA, SMS & PDF)",
                        "Output language (AI, SMS & PDF)"
                      )}
                    </p>
                    <p className="text-[11px] text-slate-500">
                      {t(
                        "Indépendant de la langue du menu : choisissez dans quelle langue les joueurs recevront le SMS.",
                        "Independent from UI language: pick which language the SMS and PDF brief will use."
                      )}
                    </p>
                  </div>
                </div>

                <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 self-start sm:self-auto">
                  <button
                    type="button"
                    onClick={() => handleSwitchCampaignLang("fr")}
                    className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-all ${
                      campaignLang === "fr"
                        ? "bg-slate-900 text-white"
                        : "text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    🇫🇷 Français
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSwitchCampaignLang("en")}
                    className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-all ${
                      campaignLang === "en"
                        ? "bg-slate-900 text-white"
                        : "text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    🇬🇧 English
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label
                    htmlFor="lever-input"
                    className="block text-xs font-semibold text-slate-700 mb-1.5"
                  >
                    {t("Idée principale / Levier", "Main offer / Lever")}
                  </label>
                  <input
                    id="lever-input"
                    type="text"
                    value={lever}
                    onChange={(e) => {
                      setLever(e.target.value);
                      setSelectedLiveIdeaId("");
                    }}
                    placeholder={t(
                      "Ex : Freebet 2$ sur match phare",
                      "e.g. $2 Freebet on top match"
                    )}
                    className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
                  />
                </div>

                <div>
                  <label
                    htmlFor="promo-input"
                    className="block text-xs font-semibold text-slate-700 mb-1.5"
                  >
                    {t(
                      "Détail promo / bonus (optionnel)",
                      "Promo / bonus detail (optional)"
                    )}
                  </label>
                  <input
                    id="promo-input"
                    type="text"
                    value={promoNote}
                    onChange={(e) => setPromoNote(e.target.value)}
                    placeholder={t(
                      "Ex : Bonus dépôt 100 % Mobile Money",
                      "e.g. 100% Mobile Money deposit bonus"
                    )}
                    className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
                  />
                </div>
              </div>
            </div>

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="submit"
                disabled={generating}
                className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-60 transition-colors"
              >
                {generating ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    {t(
                      "Génération en cours (IA + PDF + Excel)...",
                      "Generating (AI + PDF + Excel)..."
                    )}
                  </>
                ) : (
                  <>
                    <Sparkles className="h-4 w-4 text-rose-400" />
                    {t(
                      "Générer la campagne IA",
                      "Generate AI campaign"
                    )}
                  </>
                )}
              </button>
            </div>
          </form>
        )}
      </div>
    </AppShell>
  );
}
