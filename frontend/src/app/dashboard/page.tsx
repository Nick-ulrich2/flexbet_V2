"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Loader2,
  RefreshCw,
  ShieldCheck,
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

type ChartView = "critical" | "moderate" | "all_risk";
type QuickFocus = "Critique" | "Modéré";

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
  const [targets, setTargets] = useState<ChurnTarget[]>([]);

  const [loading, setLoading] = useState<boolean>(true);
  const [targetsLoading, setTargetsLoading] = useState<boolean>(false);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const [searchQuery, setSearchQuery] = useState<string>("");
  const [excludeRg, setExcludeRg] = useState<boolean>(true);
  const [chartView, setChartView] = useState<ChartView>("critical");
  const [quickFocus, setQuickFocus] = useState<QuickFocus>("Critique");
  const [selectedPersona, setSelectedPersona] = useState<string>("");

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
          const targetsRes = await fetchChurnTargets(
            activeSession.tenant.slug,
            activeSession.token,
            { excludeRg: true, limit: 40 }
          );
          if (!cancelled) {
            setTargets(targetsRes.targets);
          }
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
  }, [loadOverview, router]);

  const reloadTargetsOnly = useCallback(
    async (
      activeSession: StoredSession,
      opts: { nextExcludeRg: boolean; nextPersona: string }
    ) => {
      setTargetsLoading(true);
      try {
        const res = await fetchChurnTargets(
          activeSession.tenant.slug,
          activeSession.token,
          {
            excludeRg: opts.nextExcludeRg,
            persona: opts.nextPersona || undefined,
            limit: 40,
          }
        );
        setTargets(res.targets);
      } catch (err) {
        if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
          clearSession();
          router.replace("/login");
          return;
        }
      } finally {
        setTargetsLoading(false);
      }
    },
    [router]
  );

  async function handleToggleExcludeRg() {
    if (!session) return;
    const nextValue = !excludeRg;
    setExcludeRg(nextValue);
    if (summary?.has_model) {
      await reloadTargetsOnly(session, {
        nextExcludeRg: nextValue,
        nextPersona: selectedPersona,
      });
    }
  }

  async function handlePersonaChange(nextPersona: string) {
    setSelectedPersona(nextPersona);
    if (session && summary?.has_model) {
      await reloadTargetsOnly(session, {
        nextExcludeRg: excludeRg,
        nextPersona,
      });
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
        await reloadTargetsOnly(session, {
          nextExcludeRg: excludeRg,
          nextPersona: selectedPersona,
        });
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
        await reloadTargetsOnly(session, {
          nextExcludeRg: excludeRg,
          nextPersona: selectedPersona,
        });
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
  const criticalCount = summary?.by_risk_level?.["Critique"] ?? 0;
  const moderateCount = summary?.by_risk_level?.["Modéré"] ?? 0;
  const lowCount = summary?.by_risk_level?.["Faible"] ?? 0;
  const atRiskTotal = criticalCount + moderateCount;
  const eligibleCount = summary?.totals.eligible_marketing ?? 0;
  const excludedRgCount = summary?.totals.excluded_rg ?? 0;

  const personas = useMemo(() => summary?.by_persona ?? [], [summary]);

  const personaChartRows = useMemo(() => {
    const rows = personas.map((p) => {
      const count =
        chartView === "critical"
          ? p.critical_count
          : chartView === "moderate"
            ? p.moderate_count
            : p.critical_count + p.moderate_count;
      return {
        ...p,
        focusCount: count,
      };
    });
    const maxVal = Math.max(1, ...rows.map((r) => r.focusCount));
    return rows
      .sort((a, b) => b.focusCount - a.focusCount)
      .map((r) => ({
        ...r,
        barPct: Math.max(6, Math.round((r.focusCount / maxVal) * 100)),
      }));
  }, [personas, chartView]);

  const campaignEstimatedTargets = useMemo(() => {
    if (!summary?.has_model) return 0;
    if (selectedPersona) {
      const match = personas.find((p) => p.persona === selectedPersona);
      if (!match) return 0;
      const rawCount =
        quickFocus === "Critique" ? match.critical_count : match.moderate_count;
      if (!excludeRg || totalPlayers === 0) return rawCount;
      return Math.round(rawCount * (eligibleCount / totalPlayers));
    }
    const rawTotal = quickFocus === "Critique" ? criticalCount : moderateCount;
    if (!excludeRg || totalPlayers === 0) return rawTotal;
    return Math.round(rawTotal * (eligibleCount / totalPlayers));
  }, [
    summary,
    selectedPersona,
    personas,
    quickFocus,
    excludeRg,
    totalPlayers,
    eligibleCount,
    criticalCount,
    moderateCount,
  ]);

  const filteredTargets = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = q
      ? targets.filter(
          (t) =>
            t.player_ref.toLowerCase().includes(q) ||
            t.persona.toLowerCase().includes(q) ||
            t.top_reasons.some((r) => r.toLowerCase().includes(q))
        )
      : targets;
    return list.slice(0, 8);
  }, [targets, searchQuery]);

  if (!session || !activeTenant || !activeUser) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Chargement de votre espace...
      </main>
    );
  }

  return (
    <AppShell
      tenant={activeTenant}
      user={activeUser}
      token={session.token}
      searchValue={searchQuery}
      onSearchChange={setSearchQuery}
      searchPlaceholder="Rechercher un joueur (ex. SUB-00589) ou une raison..."
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".csv,text/csv"
        className="hidden"
        onChange={(e) => void handleFileSelected(e)}
      />

      {/* En-tête éditorial aligné sur /login */}
      <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            Bonjour, {activeUser.full_name}
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            Suivez vos joueurs sur{" "}
            <span className="font-semibold text-[#121215]">
              {activeTenant.name}
            </span>{" "}
            et repérez ceux qui risquent de partir.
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

      {/* Chargement ou plateforme sans liste de joueurs */}
      {loading ? (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <div className="space-y-6 xl:col-span-8">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            </div>
            <div className="h-56 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            <div className="h-72 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
          </div>
          <div className="space-y-6 xl:col-span-4">
            <div className="h-72 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
            <div className="h-80 animate-pulse rounded-2xl bg-[#E5E7EB]/70" />
          </div>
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
        /* Grille Bento 8 / 4 style CryptoSphere dans la charte claire FlexBet */
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          {/* COLONNE GAUCHE (8/12) */}
          <div className="space-y-6 xl:col-span-8">
            {/* 1. Trois cartes chiffres clés */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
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

              <div className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <p className="text-xs font-medium text-[#6B7280]">
                  Risquent de partir
                </p>
                <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
                  {formatCount(atRiskTotal)}
                </p>
                <p className="mt-2 text-xs font-medium text-amber-700">
                  {formatPct(atRiskTotal, totalPlayers)} du total · À recontacter
                </p>
              </div>

              <div className="rounded-2xl border border-[#E5E7EB] bg-white p-5 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
                <p className="text-xs font-medium text-[#6B7280]">
                  Départs urgents
                </p>
                <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#B10036] tabular-nums">
                  {formatCount(criticalCount)}
                </p>
                <p className="mt-2 text-xs font-medium text-[#B10036]">
                  {formatPct(criticalCount, totalPlayers)} · Priorité immédiate
                </p>
              </div>
            </div>

            {/* 2. Carte Santé de la plateforme (carte sombre signature + contrôles clairs) */}
            <section
              aria-label="Santé globale de vos joueurs"
              className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
            >
              <div className="mb-4 flex items-center justify-between gap-3">
                <div>
                  <h2 className="font-serif text-xl font-semibold text-[#121215]">
                    Santé de vos joueurs
                  </h2>
                  <p className="text-xs text-[#6B7280]">
                    Qui reste fidèle et qui peut recevoir vos messages
                  </p>
                </div>
                <span className="shrink-0 whitespace-nowrap rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3 py-1 text-[11px] font-medium text-[#374151]">
                  {formatCount(personas.length)} profils suivis
                </span>
              </div>

              <div className="grid grid-cols-1 gap-6 md:grid-cols-12 md:items-center">
                {/* Bloc carte sombre signature rappelant le visuel gauche du login */}
                <div className="relative overflow-hidden rounded-2xl bg-[#0B0A0E] p-5 text-[#FCFBFA] shadow-[0_18px_40px_-20px_rgba(18,18,21,0.55)] md:col-span-7">
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute -right-10 -bottom-10 h-44 w-44 rounded-full bg-[#B10036]/40 blur-2xl"
                  />

                  <div className="relative z-10 flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-white/80">
                      {activeTenant.name}
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-300">
                      <span className="h-2 w-2 rounded-full bg-emerald-400" />
                      Suivi actif
                    </span>
                  </div>

                  <div className="relative z-10 mt-6">
                    <p className="text-xs text-white/65">Joueurs fidèles</p>
                    <div className="mt-1 flex items-baseline gap-3">
                      <span className="font-serif text-3xl font-semibold text-white tabular-nums">
                        {formatCount(lowCount)}
                      </span>
                      <span className="text-xs font-medium text-emerald-300">
                        ({formatPct(lowCount, totalPlayers)} stables)
                      </span>
                    </div>
                  </div>

                  <div className="relative z-10 mt-5">
                    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-white/15">
                      <div
                        style={{
                          width: `${totalPlayers ? (lowCount / totalPlayers) * 100 : 0}%`,
                        }}
                        className="bg-emerald-400"
                        title="Fidèles"
                      />
                      <div
                        style={{
                          width: `${totalPlayers ? (moderateCount / totalPlayers) * 100 : 0}%`,
                        }}
                        className="bg-amber-400"
                        title="À surveiller"
                      />
                      <div
                        style={{
                          width: `${totalPlayers ? (criticalCount / totalPlayers) * 100 : 0}%`,
                        }}
                        className="bg-[#B10036]"
                        title="Départs urgents"
                      />
                    </div>
                    <div className="mt-2.5 flex flex-wrap items-center gap-4 text-[11px] text-white/80">
                      <span className="inline-flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-emerald-400" />
                        Fidèles ({formatCount(lowCount)})
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-amber-400" />
                        À surveiller ({formatCount(moderateCount)})
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-[#B10036]" />
                        Urgents ({formatCount(criticalCount)})
                      </span>
                    </div>
                  </div>
                </div>

                {/* Chiffres éligibles & interrupteur protection */}
                <div className="space-y-4 md:col-span-5">
                  <div>
                    <p className="text-xs text-[#6B7280]">
                      Joueurs contactables
                    </p>
                    <p className="mt-0.5 font-serif text-2xl font-semibold text-[#121215] tabular-nums">
                      {formatCount(eligibleCount)}
                    </p>
                  </div>

                  <div>
                    <p className="text-xs text-[#6B7280]">
                      Protégés (pas de SMS promo)
                    </p>
                    <p className="mt-0.5 text-base font-semibold text-[#374151] tabular-nums">
                      {formatCount(excludedRgCount)} joueurs
                    </p>
                  </div>

                  <div className="rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-3.5">
                    <div className="flex items-center justify-between gap-3">
                      <span className="flex items-center gap-2 text-xs font-semibold text-[#121215]">
                        <ShieldCheck className="h-4 w-4 text-emerald-600" />
                        Filtre Jeu Responsable
                      </span>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={excludeRg}
                        aria-label="Activer le filtre Jeu Responsable"
                        onClick={() => void handleToggleExcludeRg()}
                        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full transition-colors ${
                          excludeRg ? "bg-[#B10036]" : "bg-[#D1D5DB]"
                        }`}
                      >
                        <span
                          className={`inline-block h-4 w-4 transform rounded-full bg-white shadow-xs transition-transform ${
                            excludeRg ? "translate-x-6" : "translate-x-1"
                          }`}
                        />
                      </button>
                    </div>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-[#6B7280]">
                      {excludeRg
                        ? "Les joueurs en difficulté sont exclus des listes d'envoi."
                        : "Attention : tous les joueurs sont affichés, y compris protégés."}
                    </p>
                  </div>
                </div>
              </div>
            </section>

            {/* 3. Qui risque le plus de partir ? */}
            <section
              aria-label="Groupes de joueurs qui risquent le plus de partir"
              className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
            >
              <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="font-serif text-xl font-semibold text-[#121215]">
                    Qui risque le plus de partir ?
                  </h2>
                  <p className="text-xs text-[#6B7280]">
                    Classement des groupes selon le nombre de joueurs à recontacter
                  </p>
                </div>

                <div className="inline-flex rounded-xl border border-[#E5E7EB] bg-[#F3F4F6] p-1 text-xs">
                  {(
                    [
                      { id: "critical", label: "Urgents" },
                      { id: "moderate", label: "À surveiller" },
                      { id: "all_risk", label: "Tous à risque" },
                    ] as const
                  ).map((tab) => {
                    const active = chartView === tab.id;
                    return (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => setChartView(tab.id)}
                        className={`cursor-pointer whitespace-nowrap rounded-lg px-3 py-1.5 font-medium transition-colors ${
                          active
                            ? "bg-[#121215] text-white shadow-2xs"
                            : "text-[#4B5563] hover:text-[#121215]"
                        }`}
                      >
                        {tab.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-3.5">
                {personaChartRows.map((row) => {
                  const selected = selectedPersona === row.persona;
                  return (
                    <button
                      key={row.persona}
                      type="button"
                      onClick={() =>
                        void handlePersonaChange(selected ? "" : row.persona)
                      }
                      className={`w-full cursor-pointer rounded-xl border p-3.5 text-left transition-colors ${
                        selected
                          ? "border-[#B10036] bg-[#B10036]/[0.04]"
                          : "border-[#E5E7EB] bg-[#FCFBFA] hover:border-[#D1D5DB] hover:bg-white"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm">
                        <span className="font-semibold text-[#121215]">
                          {row.persona}
                        </span>
                        <div className="flex items-center gap-3 text-xs">
                          <span className="text-[#6B7280]">
                            Risque moyen :{" "}
                            <span className="font-semibold text-[#121215]">
                              {row.avg_risk_pct.toFixed(1).replace(".", ",")} %
                            </span>
                          </span>
                          <span className="font-semibold text-[#B10036] tabular-nums">
                            {formatCount(row.focusCount)} joueurs
                          </span>
                        </div>
                      </div>

                      <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-[#E5E7EB]">
                        <div
                          style={{ width: `${row.barPct}%` }}
                          className={`h-full rounded-full transition-all duration-300 ${
                            chartView === "moderate"
                              ? "bg-amber-500"
                              : "bg-[#B10036]"
                          }`}
                        />
                      </div>
                    </button>
                  );
                })}
              </div>
            </section>
          </div>

          {/* COLONNE DROITE (4/12) */}
          <div className="space-y-6 xl:col-span-4">
            {/* 4. Préparer une campagne */}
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
                    {formatCount(criticalCount)}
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
                    {formatCount(moderateCount)}
                  </p>
                  <p className="text-[11px] text-[#6B7280]">Prévention douce</p>
                </button>
              </div>

              <div className="mt-4">
                <label
                  htmlFor="persona-filter"
                  className="mb-1.5 block text-xs font-semibold text-[#1F2937]"
                >
                  Groupe de joueurs
                </label>
                <select
                  id="persona-filter"
                  value={selectedPersona}
                  onChange={(e) => void handlePersonaChange(e.target.value)}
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

              <Link
                href={`/campaigns?risk=${encodeURIComponent(quickFocus)}${
                  selectedPersona
                    ? `&persona=${encodeURIComponent(selectedPersona)}`
                    : ""
                }`}
                className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B]"
              >
                <Sparkles className="h-4 w-4" />
                <span>Créer les SMS avec l&apos;IA</span>
                <ArrowRight className="h-4 w-4" />
              </Link>
            </section>

            {/* 5. Joueurs à contacter en priorité */}
            <section
              aria-label="Joueurs à contacter en priorité"
              className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
            >
              <div className="mb-4 flex items-center justify-between gap-2">
                <div>
                  <h2 className="font-serif text-xl font-semibold text-[#121215]">
                    Joueurs à contacter
                  </h2>
                  <p className="text-xs text-[#6B7280]">
                    {selectedPersona
                      ? selectedPersona
                      : "Les plus susceptibles de partir"}
                  </p>
                </div>
                {selectedPersona && (
                  <button
                    type="button"
                    onClick={() => void handlePersonaChange("")}
                    className="shrink-0 whitespace-nowrap text-xs font-semibold text-[#B10036] hover:underline"
                  >
                    Tout voir
                  </button>
                )}
              </div>

              {targetsLoading ? (
                <div className="space-y-3">
                  <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
                  <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
                  <div className="h-14 animate-pulse rounded-xl bg-[#F3F4F6]" />
                </div>
              ) : filteredTargets.length === 0 ? (
                <p className="rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-4 text-center text-xs text-[#6B7280]">
                  Aucun joueur ne correspond à cette recherche.
                </p>
              ) : (
                <ul className="space-y-2.5">
                  {filteredTargets.map((player) => {
                    const isUrgent = player.risk_level === "Critique";
                    const mainReason =
                      player.top_reasons?.[0] || "Baisse d'activité récente";
                    return (
                      <li
                        key={player.player_ref}
                        className="flex items-center justify-between gap-3 rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] px-3.5 py-3"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span
                            aria-hidden="true"
                            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                              isUrgent
                                ? "bg-[#B10036]/10 text-[#B10036]"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            !
                          </span>
                          <div className="min-w-0">
                            <p className="truncate text-xs sm:text-sm font-semibold text-[#121215]">
                              {player.player_ref}
                            </p>
                            <p className="truncate text-[11px] text-[#6B7280]">
                              {mainReason}
                            </p>
                          </div>
                        </div>

                        <div className="shrink-0 text-right">
                          <p
                            className={`text-xs sm:text-sm font-semibold tabular-nums ${
                              isUrgent ? "text-[#B10036]" : "text-amber-700"
                            }`}
                          >
                            {player.churn_risk_pct.toFixed(1).replace(".", ",")} %
                          </p>
                          <p className="text-[11px] text-[#6B7280]">
                            {Math.round(player.days_since_last_activity)} j
                            d&apos;absence
                          </p>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </div>
        </div>
      )}
    </AppShell>
  );
}
