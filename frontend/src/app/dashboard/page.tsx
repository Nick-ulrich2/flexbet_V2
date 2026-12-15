"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Ban,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Loader2,
  RefreshCw,
  Sparkles,
  Upload,
  UserCheck,
  Users,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  fetchChurnSummary,
  fetchChurnTargets,
  fetchWorkspaceContext,
  importPlayersCsv,
  trainChurnModel,
} from "@/lib/api";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import type { ChurnSummary, ChurnTarget, WorkspaceContext } from "@/lib/types";

type ListCategory = "at_risk" | "urgent" | "never_contact";
type QuickFocus = "Critique" | "Modéré";

const PAGE_SIZE = 15;

function formatCount(value: number): string {
  return value.toLocaleString("fr-FR");
}

function formatPct(part: number, total: number): string {
  if (!total) return "0 %";
  return `${((part / total) * 100).toFixed(1).replace(".", ",")} %`;
}

export default function DashboardPage() {
  const router = useRouter();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [session, setSession] = useState<StoredSession | null>(null);
  const [context, setContext] = useState<WorkspaceContext | null>(null);
  const [summary, setSummary] = useState<ChurnSummary | null>(null);

  const [category, setCategory] = useState<ListCategory>("at_risk");
  const [selectedPersona, setSelectedPersona] = useState<string>("");
  const [pageOffset, setPageOffset] = useState<number>(0);

  const [targets, setTargets] = useState<ChurnTarget[]>([]);
  const [totalMatching, setTotalMatching] = useState<number>(0);
  const [categoryCounts, setCategoryCounts] = useState({
    atRisk: 0,
    urgent: 0,
    neverContact: 0,
  });

  const [loading, setLoading] = useState<boolean>(true);
  const [targetsLoading, setTargetsLoading] = useState<boolean>(false);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const [quickFocus, setQuickFocus] = useState<QuickFocus>("Critique");
  const [campaignPersona, setCampaignPersona] = useState<string>("");

  const fetchCategoryCounts = useCallback(
    async (slug: string, token: string) => {
      const [atRiskRes, urgentRes, neverRes] = await Promise.all([
        fetchChurnTargets(slug, token, {
          excludeRg: true,
          riskLevel: "at_risk",
          limit: 1,
        }),
        fetchChurnTargets(slug, token, {
          excludeRg: true,
          riskLevel: "Critique",
          limit: 1,
        }),
        fetchChurnTargets(slug, token, {
          excludeRg: false,
          onlyRg: true,
          limit: 1,
        }),
      ]);
      setCategoryCounts({
        atRisk: atRiskRes.total_matching,
        urgent: urgentRes.total_matching,
        neverContact: neverRes.total_matching,
      });
    },
    []
  );

  const fetchActiveList = useCallback(
    async (
      slug: string,
      token: string,
      opts: { cat: ListCategory; persona: string; offset: number }
    ) => {
      const params =
        opts.cat === "never_contact"
          ? {
              excludeRg: false,
              onlyRg: true,
              persona: opts.persona || undefined,
              limit: PAGE_SIZE,
              offset: opts.offset,
            }
          : opts.cat === "urgent"
            ? {
                excludeRg: true,
                onlyRg: false,
                riskLevel: "Critique",
                persona: opts.persona || undefined,
                limit: PAGE_SIZE,
                offset: opts.offset,
              }
            : {
                excludeRg: true,
                onlyRg: false,
                riskLevel: "at_risk",
                persona: opts.persona || undefined,
                limit: PAGE_SIZE,
                offset: opts.offset,
              };

      const res = await fetchChurnTargets(slug, token, params);
      setTargets(res.targets);
      setTotalMatching(res.total_matching);
    },
    []
  );

  const loadOverview = useCallback(async (activeSession: StoredSession) => {
    const [ws, churnSum] = await Promise.all([
      fetchWorkspaceContext(activeSession.tenant.slug, activeSession.token),
      fetchChurnSummary(activeSession.tenant.slug, activeSession.token),
    ]);
    setSession(activeSession);
    setContext(ws);
    setSummary(churnSum);
    return churnSum;
  }, []);

  useEffect(() => {
    const stored = readSession();
    if (!stored) {
      router.replace("/login");
      return;
    }

    let cancelled = false;
    async function init(activeSession: StoredSession) {
      try {
        const churnSum = await loadOverview(activeSession);
        if (cancelled) return;
        if (churnSum.has_model) {
          await Promise.all([
            fetchCategoryCounts(activeSession.tenant.slug, activeSession.token),
            fetchActiveList(activeSession.tenant.slug, activeSession.token, {
              cat: "at_risk",
              persona: "",
              offset: 0,
            }),
          ]);
        }
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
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
                : "Impossible de charger les données de cette plateforme.",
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
  }, [fetchActiveList, fetchCategoryCounts, loadOverview, router]);

  async function applyListFilter(opts: {
    cat: ListCategory;
    persona: string;
    offset: number;
  }) {
    if (!session || !summary?.has_model) return;
    setCategory(opts.cat);
    setSelectedPersona(opts.persona);
    setPageOffset(opts.offset);
    setTargetsLoading(true);
    try {
      await fetchActiveList(session.tenant.slug, session.token, opts);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        clearSession();
        router.replace("/login");
        return;
      }
    } finally {
      setTargetsLoading(false);
    }
  }

  async function handleRetrain() {
    if (!session) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const trained = await trainChurnModel(
        session.tenant.slug,
        session.token
      );
      const churnSum = await loadOverview(session);
      if (churnSum.has_model) {
        await Promise.all([
          fetchCategoryCounts(session.tenant.slug, session.token),
          fetchActiveList(session.tenant.slug, session.token, {
            cat: category,
            persona: selectedPersona,
            offset: 0,
          }),
        ]);
        setPageOffset(0);
      }
      setFeedback({
        type: "success",
        text: `Analyse mise à jour : ${formatCount(trained.scored_players_count)} joueurs évalués.`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Impossible de relancer l'analyse pour cette plateforme.",
      });
    } finally {
      setActionBusy(false);
    }
  }

  async function handleFileSelected(
    event: React.ChangeEvent<HTMLInputElement>
  ) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || !session) return;

    setActionBusy(true);
    setFeedback(null);
    try {
      const csvText = await file.text();
      const imported = await importPlayersCsv(
        session.tenant.slug,
        session.token,
        csvText
      );
      await trainChurnModel(session.tenant.slug, session.token);
      const churnSum = await loadOverview(session);
      if (churnSum.has_model) {
        await Promise.all([
          fetchCategoryCounts(session.tenant.slug, session.token),
          fetchActiveList(session.tenant.slug, session.token, {
            cat: category,
            persona: selectedPersona,
            offset: 0,
          }),
        ]);
        setPageOffset(0);
      }
      setFeedback({
        type: "success",
        text: `Fichier importé (${formatCount(imported.rows_imported)} lignes) et liste de joueurs mise à jour.`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Erreur lors de l'import du fichier CSV.",
      });
    } finally {
      setActionBusy(false);
    }
  }

  const activeTenant = context?.tenant ?? session?.tenant;
  const activeUser = context?.user ?? session?.user;

  const totalPlayers = summary?.totals.total_players ?? 0;
  const eligibleCount = summary?.totals.eligible_marketing ?? 0;

  const personas = useMemo(() => summary?.by_persona ?? [], [summary]);

  const campaignEstimatedTargets = useMemo(() => {
    if (!summary?.has_model) return 0;
    if (campaignPersona) {
      const match = personas.find((p) => p.persona === campaignPersona);
      if (!match) return 0;
      const rawCount =
        quickFocus === "Critique" ? match.critical_count : match.moderate_count;
      return totalPlayers === 0
        ? rawCount
        : Math.round(rawCount * (eligibleCount / totalPlayers));
    }
    return quickFocus === "Critique"
      ? categoryCounts.urgent
      : Math.max(0, categoryCounts.atRisk - categoryCounts.urgent);
  }, [
    summary,
    campaignPersona,
    personas,
    quickFocus,
    totalPlayers,
    eligibleCount,
    categoryCounts,
  ]);

  if (!session || !activeTenant || !activeUser) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Chargement de votre espace...
      </main>
    );
  }

  const startIndex = totalMatching === 0 ? 0 : pageOffset + 1;
  const endIndex = Math.min(pageOffset + targets.length, totalMatching);
  const canPrev = pageOffset > 0;
  const canNext = pageOffset + PAGE_SIZE < totalMatching;

  return (
    <AppShell tenant={activeTenant} user={activeUser} token={session.token}>
      <input
        ref={fileInputRef}
        type="file"
        accept=".csv,text/csv"
        className="hidden"
        onChange={(e) => void handleFileSelected(e)}
      />

      {/* En-tête simple demandé */}
      <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            Bonjour, Manager
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            Suivez vos joueurs sur &laquo;{activeTenant.name}&raquo; et repérez
            ceux qui risquent de partir.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={actionBusy}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-4 py-2.5 text-xs sm:text-sm font-medium text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors hover:border-[#9CA3AF] hover:bg-[#F9FAFB] disabled:opacity-60"
          >
            <Upload className="h-4 w-4 text-[#4B5563]" />
            <span>Importer joueurs (.csv)</span>
          </button>

          <button
            type="button"
            disabled={actionBusy}
            onClick={() => void handleRetrain()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs sm:text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:opacity-60"
          >
            {actionBusy ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            <span>Actualiser l&apos;analyse</span>
          </button>
        </div>
      </div>

      {/* Message de retour import / actualisation */}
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
        <div className="space-y-6">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
          </div>
          <div className="h-96 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
        </div>
      ) : !summary?.has_model ? (
        <section className="rounded-2xl border border-[#E5E7EB] bg-white p-8 sm:p-10 text-center shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-[#B10036]/10 text-[#B10036]">
            <Users className="h-6 w-6" />
          </div>
          <h2 className="mt-4 font-serif text-xl font-semibold text-[#121215]">
            Aucun joueur analysé pour {activeTenant.name}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#6B7280]">
            Cette plateforme ne contient pas encore de liste de joueurs.
            Importez un fichier CSV pour repérer automatiquement ceux qui
            risquent de partir.
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-5 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] hover:bg-[#8E002B]"
            >
              <Upload className="h-4 w-4" />
              <span>Importer un fichier joueurs (.csv)</span>
            </button>
          </div>
        </section>
      ) : (
        <>
          {/* 4 Cartes chiffres clés (cliquables pour filtrer les listes en dessous) */}
          <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <div className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
              <p className="text-xs font-medium text-[#6B7280]">
                Total des joueurs
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
                {formatCount(totalPlayers)}
              </p>
              <p className="mt-2 text-xs text-[#6B7280]">
                Base complète de la plateforme
              </p>
            </div>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "at_risk",
                  persona: selectedPersona,
                  offset: 0,
                })
              }
              className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
                category === "at_risk"
                  ? "border-[#121215] ring-1 ring-[#121215]/10"
                  : "border-[#E5E7EB] hover:border-[#D1D5DB]"
              }`}
            >
              <p className="text-xs font-medium text-[#6B7280]">
                Risquent de partir
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
                {formatCount(categoryCounts.atRisk)}
              </p>
              <p className="mt-2 text-xs font-medium text-amber-700">
                {formatPct(categoryCounts.atRisk, totalPlayers)} · Contactables
              </p>
            </button>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "urgent",
                  persona: selectedPersona,
                  offset: 0,
                })
              }
              className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
                category === "urgent"
                  ? "border-[#B10036] ring-1 ring-[#B10036]/15"
                  : "border-[#E5E7EB] hover:border-[#D1D5DB]"
              }`}
            >
              <p className="text-xs font-medium text-[#6B7280]">
                Départs urgents
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#B10036] tabular-nums">
                {formatCount(categoryCounts.urgent)}
              </p>
              <p className="mt-2 text-xs font-medium text-[#B10036]">
                {formatPct(categoryCounts.urgent, totalPlayers)} · Action rapide
              </p>
            </button>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "never_contact",
                  persona: selectedPersona,
                  offset: 0,
                })
              }
              className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
                category === "never_contact"
                  ? "border-[#121215] ring-1 ring-[#121215]/10"
                  : "border-[#E5E7EB] hover:border-[#D1D5DB]"
              }`}
            >
              <p className="text-xs font-medium text-[#6B7280]">
                À ne jamais contacter
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#374151] tabular-nums">
                {formatCount(categoryCounts.neverContact)}
              </p>
              <p className="mt-2 text-xs font-medium text-[#6B7280]">
                Exclus · Jeu Responsable
              </p>
            </button>
          </div>

          {/* Zone principale : 8 cols Liste filtrable 3 catégories / 4 cols Préparer campagne */}
          <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
            {/* GAUCHE : 3 catégories filtrables */}
            <section
              aria-label="Listes de joueurs par catégorie"
              className="xl:col-span-8 rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
            >
              <div className="flex flex-col gap-4 border-b border-[#E5E7EB] pb-4">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <div>
                    <h2 className="font-serif text-xl font-semibold text-[#121215]">
                      Listes des joueurs
                    </h2>
                    <p className="text-xs text-[#6B7280]">
                      {category === "at_risk" &&
                        "Tous les joueurs contactables qui montrent des signes de départ."}
                      {category === "urgent" &&
                        "Les joueurs à recontacter immédiatement (risque critique, hors profils bloqués)."}
                      {category === "never_contact" &&
                        "Joueurs protégés (Jeu Responsable) : envoi de SMS et promos strictement interdit."}
                    </p>
                  </div>

                  {/* Filtre par groupe */}
                  <select
                    aria-label="Filtrer par groupe de joueurs"
                    value={selectedPersona}
                    onChange={(e) =>
                      void applyListFilter({
                        cat: category,
                        persona: e.target.value,
                        offset: 0,
                      })
                    }
                    className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                  >
                    <option value="">Tous les profils</option>
                    {personas.map((p) => (
                      <option key={p.persona} value={p.persona}>
                        {p.persona}
                      </option>
                    ))}
                  </select>
                </div>

                {/* 3 Onglets catégories */}
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      void applyListFilter({
                        cat: "at_risk",
                        persona: selectedPersona,
                        offset: 0,
                      })
                    }
                    className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                      category === "at_risk"
                        ? "bg-[#121215] text-white"
                        : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                    }`}
                  >
                    <span>Risquent de partir</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                        category === "at_risk"
                          ? "bg-white/15 text-white"
                          : "bg-white text-[#121215]"
                      }`}
                    >
                      {formatCount(categoryCounts.atRisk)}
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      void applyListFilter({
                        cat: "urgent",
                        persona: selectedPersona,
                        offset: 0,
                      })
                    }
                    className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                      category === "urgent"
                        ? "bg-[#B10036] text-white"
                        : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                    }`}
                  >
                    <span>Départs urgents</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                        category === "urgent"
                          ? "bg-white/20 text-white"
                          : "bg-white text-[#B10036]"
                      }`}
                    >
                      {formatCount(categoryCounts.urgent)}
                    </span>
                  </button>

                  <button
                    type="button"
                    onClick={() =>
                      void applyListFilter({
                        cat: "never_contact",
                        persona: selectedPersona,
                        offset: 0,
                      })
                    }
                    className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                      category === "never_contact"
                        ? "bg-[#121215] text-white"
                        : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                    }`}
                  >
                    <Ban className="h-3.5 w-3.5" />
                    <span>À ne jamais contacter</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                        category === "never_contact"
                          ? "bg-white/15 text-white"
                          : "bg-white text-[#374151]"
                      }`}
                    >
                      {formatCount(categoryCounts.neverContact)}
                    </span>
                  </button>
                </div>
              </div>

              {/* Tableau propre adapté à la catégorie choisie */}
              {targetsLoading ? (
                <div className="mt-4 space-y-2.5">
                  <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                  <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                  <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                  <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                </div>
              ) : targets.length === 0 ? (
                <p className="mt-6 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-6 text-center text-xs text-[#6B7280]">
                  Aucun joueur trouvé dans cette catégorie.
                </p>
              ) : (
                <div className="mt-4 overflow-x-auto">
                  <table className="w-full min-w-[580px] border-collapse text-left text-xs sm:text-[13px]">
                    <thead>
                      <tr className="border-b border-[#E5E7EB] text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                        <th className="py-2.5 pr-4">Joueur &amp; profil</th>
                        <th className="py-2.5 px-3">
                          {category === "never_contact"
                            ? "Règle d'envoi"
                            : "Niveau & risque"}
                        </th>
                        <th className="py-2.5 px-3">
                          {category === "at_risk"
                            ? "Absence"
                            : "Absence & paiements"}
                        </th>
                        <th className="py-2.5 pl-3">
                          {category === "never_contact"
                            ? "Motif d'exclusion"
                            : category === "urgent"
                              ? "Raisons détectées"
                              : "Raison principale"}
                        </th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#F3F4F6]">
                      {targets.map((player) => {
                        const isCrit = player.risk_level === "Critique";
                        return (
                          <tr
                            key={player.player_ref}
                            className="hover:bg-[#FCFBFA]"
                          >
                            <td className="py-3 pr-4">
                              <p className="font-semibold text-[#121215]">
                                {player.player_ref}
                              </p>
                              <p className="text-[11px] text-[#6B7280]">
                                {player.persona}
                              </p>
                            </td>

                            <td className="py-3 px-3 whitespace-nowrap">
                              {category === "never_contact" ? (
                                <span className="inline-flex items-center gap-1 rounded-full bg-[#121215] px-2.5 py-1 text-[11px] font-semibold text-white">
                                  <Ban className="h-3 w-3 text-[#FB7185]" />
                                  Ne jamais contacter
                                </span>
                              ) : (
                                <span
                                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums ${
                                    isCrit
                                      ? "bg-[#B10036]/10 text-[#B10036]"
                                      : "bg-amber-100 text-amber-800"
                                  }`}
                                >
                                  {player.risk_level} ·{" "}
                                  {player.churn_risk_pct
                                    .toFixed(1)
                                    .replace(".", ",")}{" "}
                                  %
                                </span>
                              )}
                            </td>

                            <td className="py-3 px-3 whitespace-nowrap text-xs text-[#374151]">
                              <p className="font-medium tabular-nums">
                                {Math.round(player.days_since_last_activity)} j
                                sans pari
                              </p>
                              {category !== "at_risk" && (
                                <p className="text-[11px] text-[#6B7280]">
                                  {player.payment_failures} échec(s) ·{" "}
                                  {player.payment_method}
                                </p>
                              )}
                            </td>

                            <td className="py-3 pl-3 text-xs text-[#4B5563]">
                              {category === "never_contact" ? (
                                <span>
                                  Protection Jeu Responsable (envoi bloqué)
                                </span>
                              ) : category === "urgent" ? (
                                <span>
                                  {(player.top_reasons || [])
                                    .slice(0, 2)
                                    .join(" · ") || "Baisse d'activité marquée"}
                                </span>
                              ) : (
                                <span>
                                  {player.top_reasons?.[0] ||
                                    "Baisse d'activité récente"}
                                </span>
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Pagination */}
              {totalMatching > 0 && (
                <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[#E5E7EB] pt-4 text-xs text-[#6B7280]">
                  <span>
                    Affichage{" "}
                    <strong className="text-[#121215]">
                      {formatCount(startIndex)}–{formatCount(endIndex)}
                    </strong>{" "}
                    sur{" "}
                    <strong className="text-[#121215]">
                      {formatCount(totalMatching)}
                    </strong>
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!canPrev || targetsLoading}
                      onClick={() =>
                        void applyListFilter({
                          cat: category,
                          persona: selectedPersona,
                          offset: Math.max(0, pageOffset - PAGE_SIZE),
                        })
                      }
                      className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      <ChevronLeft className="h-3.5 w-3.5" />
                      Précédent
                    </button>
                    <button
                      type="button"
                      disabled={!canNext || targetsLoading}
                      onClick={() =>
                        void applyListFilter({
                          cat: category,
                          persona: selectedPersona,
                          offset: pageOffset + PAGE_SIZE,
                        })
                      }
                      className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
                    >
                      Suivant
                      <ChevronRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </section>

            {/* DROITE : Préparer une campagne */}
            <aside className="xl:col-span-4">
              <section
                aria-label="Préparer une campagne SMS"
                className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
              >
                <div className="flex items-center justify-between gap-3">
                  <h2 className="font-serif text-xl font-semibold text-[#121215]">
                    Préparer une campagne
                  </h2>
                  <Link
                    href="/campaigns"
                    className="shrink-0 whitespace-nowrap text-xs font-semibold text-[#B10036] hover:underline"
                  >
                    Ouvrir l&apos;outil
                  </Link>
                </div>
                <p className="mt-1 text-xs text-[#6B7280]">
                  Choisissez qui vous voulez recontacter en premier
                </p>

                <div className="mt-4 grid grid-cols-2 gap-3">
                  <button
                    type="button"
                    onClick={() => setQuickFocus("Critique")}
                    className={`cursor-pointer rounded-xl border p-3.5 text-left transition-all ${
                      quickFocus === "Critique"
                        ? "border-[#B10036] bg-[#B10036]/[0.06]"
                        : "border-[#E5E7EB] bg-[#F9FAFB] hover:border-[#D1D5DB]"
                    }`}
                  >
                    <p className="text-[11px] font-semibold text-[#B10036]">
                      Départs urgents
                    </p>
                    <p className="mt-1 font-serif text-xl font-semibold text-[#121215] tabular-nums">
                      {formatCount(categoryCounts.urgent)}
                    </p>
                    <p className="text-[11px] text-[#6B7280]">Priorité haute</p>
                  </button>

                  <button
                    type="button"
                    onClick={() => setQuickFocus("Modéré")}
                    className={`cursor-pointer rounded-xl border p-3.5 text-left transition-all ${
                      quickFocus === "Modéré"
                        ? "border-amber-500 bg-amber-50"
                        : "border-[#E5E7EB] bg-[#F9FAFB] hover:border-[#D1D5DB]"
                    }`}
                  >
                    <p className="text-[11px] font-semibold text-amber-700">
                      À surveiller
                    </p>
                    <p className="mt-1 font-serif text-xl font-semibold text-[#121215] tabular-nums">
                      {formatCount(
                        Math.max(0, categoryCounts.atRisk - categoryCounts.urgent)
                      )}
                    </p>
                    <p className="text-[11px] text-[#6B7280]">
                      Prévention douce
                    </p>
                  </button>
                </div>

                <div className="mt-4">
                  <label
                    htmlFor="campaign-persona"
                    className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                  >
                    Groupe de joueurs
                  </label>
                  <select
                    id="campaign-persona"
                    value={campaignPersona}
                    onChange={(e) => setCampaignPersona(e.target.value)}
                    className="w-full rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] focus:border-[#B10036] focus:outline-none focus:ring-2 focus:ring-[#B10036]/12"
                  >
                    <option value="">Tous les profils</option>
                    {personas.map((p) => (
                      <option key={p.persona} value={p.persona}>
                        {p.persona}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="mt-4 flex items-center justify-between rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] px-3.5 py-3">
                  <span className="flex items-center gap-2 text-xs text-[#4B5563]">
                    <UserCheck className="h-4 w-4 text-emerald-600" />
                    Personnes prêtes à recevoir un SMS
                  </span>
                  <span className="text-sm font-semibold text-[#121215] tabular-nums">
                    {formatCount(campaignEstimatedTargets)}
                  </span>
                </div>

                <p className="mt-3 text-[11px] leading-relaxed text-[#6B7280]">
                  Les{" "}
                  <strong className="text-[#121215]">
                    {formatCount(categoryCounts.neverContact)}
                  </strong>{" "}
                  joueurs de la liste &laquo;À ne jamais contacter&raquo; sont
                  automatiquement retirés.
                </p>

                <Link
                  href={`/campaigns?risk=${encodeURIComponent(quickFocus)}${
                    campaignPersona
                      ? `&persona=${encodeURIComponent(campaignPersona)}`
                      : ""
                  }`}
                  className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B]"
                >
                  <Sparkles className="h-4 w-4" />
                  <span>Créer les SMS avec l&apos;IA</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </section>
            </aside>
          </div>
        </>
      )}
    </AppShell>
  );
}
