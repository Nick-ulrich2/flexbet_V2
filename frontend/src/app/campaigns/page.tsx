"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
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

const PROMO_TAG = "[Ajouter promo/offre dispo sur la plateforme si nécessaire]";

function formatCount(val: number): string {
  return val.toLocaleString("fr-FR");
}

function formatShortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "";
  return parsed.toLocaleDateString("fr-FR", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default function CampaignsPage() {
  const router = useRouter();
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

        // Pré-remplissage depuis Page 2 (?persona=...&risk=...)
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

        // Pré-remplissage depuis Page 3 (?matchId=...&match=...)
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
        // Ignorer si les matchs ne sont pas encore disponibles
      }
    }
    void loadMatchesLazy();
    return () => {
      cancelled = true;
    };
  }, [activeTab, session, matches.length]);

  // Calculs exacts alignés à 100 % sur la Page 2 (hors joueurs protégés)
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
        text: "Importez d'abord une liste de joueurs sur la Vue d'ensemble avant de générer une campagne.",
      });
      return;
    }
    if (selectedAudienceCount === 0) {
      setFeedback({
        type: "error",
        text: "Aucun joueur contactable ne correspond à cette sélection. Choisissez une autre priorité ou «Tous les profils».",
      });
      return;
    }

    const leverText =
      chosenMatch !== null
        ? `Réactivation sur ${chosenMatch.home_team} vs ${chosenMatch.away_team} (${chosenMatch.competition})`
        : riskScope === "Modéré"
          ? "Fidélisation préventive avant décrochage"
          : "Réactivation urgente sur les grands matchs du moment";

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
        text: `Campagne prête : SMS rédigé + ${formatCount(
          created.exported_targets_count
        )} joueurs dans l'Excel (joueurs protégés exclus).`,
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
      {/* En-tête simple avec 2 onglets exclusifs */}
      <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            Campagnes &amp; SMS IA
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            Préparez vos messages SMS et vos listes de joueurs à contacter sur
            &laquo;{session.tenant.name}&raquo;.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-[#E5E7EB] bg-white p-1 shadow-[0_1px_2px_rgba(18,18,21,0.04)]">
          <button
            type="button"
            onClick={() => setActiveTab("new")}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-xs sm:text-sm font-semibold transition-colors ${
              activeTab === "new"
                ? "bg-[#B10036] text-white"
                : "text-[#374151] hover:bg-[#F9FAFB]"
            }`}
          >
            <Plus className="h-4 w-4" />
            <span>Nouvelle campagne</span>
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
            <span>Mes campagnes ({campaigns.length})</span>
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
            Fermer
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
          {/* ÉTAPE 1 : QUI CONTACTER */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                1
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  Qui voulez-vous contacter ?
                </h2>
                <p className="text-xs text-[#6B7280]">
                  Les chiffres ci-dessous correspondent exactement aux listes de
                  la Vue d&apos;ensemble.
                </p>
              </div>
            </div>

            <div className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="camp-persona"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Profil de joueurs
                </label>
                <select
                  id="camp-persona"
                  value={targetPersona}
                  onChange={(e) => setTargetPersona(e.target.value)}
                  disabled={generating || personas.length === 0}
                  className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-sm font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                >
                  {personas.length === 0 ? (
                    <option value="ALL">Aucun profil analysé</option>
                  ) : (
                    <>
                      <option value="ALL">
                        Tous les profils réunis (
                        {formatCount(
                          personas.reduce(
                            (acc, p) =>
                              acc + (p.critical_count ?? 0) + (p.moderate_count ?? 0),
                            0
                          )
                        )}{" "}
                        à risque)
                      </option>
                      {personas.map((p) => (
                        <option key={p.persona} value={p.persona}>
                          {p.persona} ({formatCount(p.critical_count)} urgents ·{" "}
                          {formatCount(p.moderate_count)} à surveiller)
                        </option>
                      ))}
                    </>
                  )}
                </select>
              </div>

              <div>
                <p className="mb-2 text-xs font-semibold text-[#1F2937]">
                  Niveau de priorité
                </p>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  {(
                    [
                      {
                        id: "Critique" as const,
                        title: "Départs urgents",
                        desc: "Joueurs prêts à partir bientôt",
                        count: audienceCounts.urgent,
                      },
                      {
                        id: "Modéré" as const,
                        title: "À surveiller",
                        desc: "Signes de baisse récente",
                        count: audienceCounts.moderate,
                      },
                      {
                        id: "at_risk" as const,
                        title: "Tous à risque",
                        desc: "Urgents + À surveiller réunis",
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

              {/* Encadré aperçu cohérence */}
              <div className="flex flex-col gap-2 rounded-xl border border-emerald-200 bg-emerald-50/70 px-4 py-3 text-xs text-emerald-950 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-center gap-2">
                  <Users className="h-4 w-4 shrink-0 text-emerald-700" />
                  <span>
                    <strong className="text-sm">
                      {formatCount(selectedAudienceCount)} joueurs
                    </strong>{" "}
                    seront exportés dans votre fichier Excel pour recevoir le SMS.
                  </span>
                </div>
                <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-emerald-800">
                  <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
                  {formatCount(audienceCounts.segmentExcludedRg)} joueurs protégés
                  exclus
                </span>
              </div>
            </div>
          </section>

          {/* ÉTAPE 2 : QUEL MATCH METTRE EN AVANT */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                2
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  Quel match mettre en avant ?
                </h2>
                <p className="text-xs text-[#6B7280]">
                  L&apos;IA mentionne le match et ses vraies cotes pour donner
                  envie au joueur de revenir.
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
                Laisser l&apos;IA choisir le meilleur match (recommandé)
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
                Choisir un match précis ({matches.length} disponibles)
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
                    placeholder="Rechercher une équipe ou compétition..."
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white py-2 pl-9 pr-3 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:outline-none"
                  />
                </div>

                {filteredMatches.length === 0 ? (
                  <p className="text-xs text-[#6B7280]">
                    Aucun match trouvé pour cette recherche. Essayez un autre
                    nom d&apos;équipe ou passez en mode automatique.
                  </p>
                ) : (
                  <select
                    aria-label="Sélectionner un match"
                    value={chosenMatch?.external_match_id ?? ""}
                    onChange={(e) => setSelectedMatchId(e.target.value)}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3 py-2.5 text-xs sm:text-sm font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                  >
                    {filteredMatches.map((m) => {
                      const statusTag =
                        m.match_status === "live" ? "[EN DIRECT] " : "";
                      const oddsText = m.odds?.["1"]
                        ? ` · Cotes ${m.odds["1"]} / ${m.odds.X ?? "—"} / ${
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
                      Match sélectionné :{" "}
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

          {/* ÉTAPE 3 : PROMO FACULTATIVE + BOUTON GÉNÉRER */}
          <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex items-center gap-3">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#121215] text-xs font-bold text-white">
                3
              </span>
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#121215]">
                  Avez-vous une offre ou promo à mentionner ?{" "}
                  <span className="font-sans text-xs font-normal text-[#6B7280]">
                    (facultatif)
                  </span>
                </h2>
                <p className="text-xs text-[#6B7280]">
                  Si vous laissez ce champ vide, l&apos;IA mettra un petit repère
                  dans le SMS pour que vous puissiez ajouter une promo plus tard.
                </p>
              </div>
            </div>

            <div className="mt-4">
              <input
                id="camp-promo"
                type="text"
                value={promoNote}
                onChange={(e) => setPromoNote(e.target.value)}
                placeholder="Ex. Bonus 10% sur votre prochain dépôt aujourd'hui"
                className="w-full rounded-xl border border-[#D1D5DB] bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
              />
            </div>

            <div className="mt-6 flex flex-col gap-3 border-t border-[#E5E7EB] pt-5 sm:flex-row sm:items-center sm:justify-between">
              <p className="text-xs text-[#6B7280]">
                L&apos;IA génère le SMS, le plan PDF et votre liste Excel prête à
                utiliser.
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
                    ? "Rédaction du SMS en cours..."
                    : `Générer mon SMS et ma liste (${formatCount(
                        selectedAudienceCount
                      )} joueurs)`}
                </span>
              </button>
            </div>
          </section>
        </form>
      ) : campaigns.length === 0 ? (
        /* ================= AUCUNE CAMPAGNE POUR L'INSTANT ================= */
        <section className="mx-auto max-w-2xl rounded-2xl border border-dashed border-[#D1D5DB] bg-white p-10 text-center">
          <Sparkles className="mx-auto h-8 w-8 text-[#B10036]" />
          <h2 className="mt-3 font-serif text-xl font-semibold text-[#121215]">
            Aucune campagne créée pour le moment
          </h2>
          <p className="mx-auto mt-2 max-w-md text-xs sm:text-sm text-[#6B7280]">
            Créez votre première campagne en 3 étapes pour obtenir un SMS prêt à
            envoyer et votre fichier Excel de joueurs.
          </p>
          <button
            type="button"
            onClick={() => setActiveTab("new")}
            className="mt-5 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#8E002B]"
          >
            <Plus className="h-4 w-4" />
            <span>Créer ma première campagne</span>
          </button>
        </section>
      ) : (
        /* ================= VUE 2 : MES CAMPAGNES (LECTURE CLAIRE) ================= */
        <div className="mx-auto max-w-4xl space-y-6">
          {/* Sélecteur propre de campagne */}
          <div className="flex flex-col gap-3 rounded-2xl border border-[#E5E7EB] bg-white p-4 sm:flex-row sm:items-center sm:justify-between shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
            <div className="flex flex-1 items-center gap-3">
              <Calendar className="h-4 w-4 shrink-0 text-[#6B7280]" />
              <select
                aria-label="Choisir une campagne enregistrée"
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
                      {c.title} ({formatCount(c.exported_targets_count)} joueurs)
                    </option>
                  );
                })}
              </select>
            </div>

            <button
              type="button"
              onClick={() => setActiveTab("new")}
              className="inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-xl bg-[#B10036] px-4 py-2 text-xs font-semibold text-white hover:bg-[#8E002B]"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Nouvelle campagne</span>
            </button>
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
                        joueurs protégés exclus
                      </span>
                      <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-1 text-[11px] font-semibold text-[#121215]">
                        {formatCount(selectedCampaign.exported_targets_count)}{" "}
                        joueurs à contacter
                      </span>
                    </div>

                    <h2 className="mt-2.5 font-serif text-2xl font-semibold text-[#121215]">
                      {selectedCampaign.title}
                    </h2>
                    <p className="mt-1 text-xs text-[#6B7280]">
                      Cible :{" "}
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
                      <span>Télécharger le plan (PDF)</span>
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
                      <span>Télécharger la liste (Excel)</span>
                    </button>
                  </div>
                </div>
              </section>

              {/* CARTE 2 : SMS PRÊT À ENVOYER */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="font-serif text-xl font-semibold text-[#121215]">
                      SMS prêt à envoyer
                    </h3>
                    <p className="text-xs text-[#6B7280]">
                      Modifiez le texte si besoin, enregistrez, puis copiez-le
                      dans votre outil d&apos;envoi SMS.
                    </p>
                  </div>

                  <span className="rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3 py-1 text-xs font-medium text-[#374151] tabular-nums">
                    {smsCharCount} / 160 caractères · {smsSegments} SMS
                  </span>
                </div>

                {hasPromoTag && (
                  <p className="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs text-amber-900">
                    Pensez à remplacer{" "}
                    <strong>{PROMO_TAG}</strong> par votre code promo ou à
                    effacer cette mention avant l&apos;envoi.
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
                        {savingSms ? "Enregistrement..." : "Enregistrer"}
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

              {/* CARTE 3 : PLAN D'ACTION STRUCTURÉ */}
              <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)] space-y-5">
                <h3 className="font-serif text-xl font-semibold text-[#121215]">
                  Plan d&apos;action pour l&apos;équipe
                </h3>

                <div className="rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] p-4">
                  <p className="text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                    Objectif
                  </p>
                  <p className="mt-1 text-sm text-[#121215]">
                    {selectedCampaign.brief?.campaign_objective}
                  </p>
                </div>

                {selectedCampaign.brief?.featured_matches?.length > 0 && (
                  <div>
                    <h4 className="text-xs font-semibold uppercase tracking-wide text-[#6B7280]">
                      Match(s) mis en avant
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
                      Étapes à suivre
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
                      Règles &amp; paiements locaux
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
