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

  const loadOverview = useCallback(
    async (activeSession: StoredSession) => {
      const [ws, churnSum] = await Promise.all([
        fetchWorkspaceContext(activeSession.tenant.slug, activeSession.token),
        fetchChurnSummary(activeSession.tenant.slug, activeSession.token),
      ]);
      setSession(activeSession);
      setContext(ws);
      setSummary(churnSum);
      return churnSum;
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
      <main className="flex min-h-screen items-center justify-center bg-[#090B10] text-sm text-[#8B93A7]">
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

      {/* En-tête d'accueil */}
      <div className="mb-6 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
            Bonjour, {activeUser.full_name}
          </h1>
          <p className="mt-1 text-sm text-[#8B93A7]">
            Suivez vos joueurs sur{" "}
            <span className="font-medium text-white">{activeTenant.name}</span>{" "}
            et repérez ceux qui risquent de partir.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            disabled={actionBusy}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-white/[0.1] bg-[#121620] px-4 py-2.5 text-xs sm:text-sm font-medium text-[#E5E7EB] transition-colors hover:border-white/25 hover:bg-[#191F2E] disabled:opacity-60"
          >
            <Upload className="h-4 w-4 text-[#9CA3AF]" />
            <span>Importer joueurs (.csv)</span>
          </button>

          <button
            type="button"
            disabled={actionBusy}
            onClick={() => void handleRetrain()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs sm:text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.7)] transition-colors hover:bg-[#8E002B] disabled:opacity-60"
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
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-[#B10036]/40 bg-[#B10036]/15 text-rose-200"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {feedback.type === "success" ? (
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#FB7185]" />
            )}
            <span>{feedback.text}</span>
          </div>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="text-xs text-white/70 hover:text-white"
          >
            Fermer
          </button>
        </div>
      )}

      {/* État initial de chargement ou plateforme sans liste de joueurs */}
      {loading ? (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <div className="space-y-6 xl:col-span-8">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="h-28 animate-pulse rounded-2xl bg-[#11141C]" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#11141C]" />
              <div className="h-28 animate-pulse rounded-2xl bg-[#11141C]" />
            </div>
            <div className="h-56 animate-pulse rounded-2xl bg-[#11141C]" />
            <div className="h-72 animate-pulse rounded-2xl bg-[#11141C]" />
          </div>
          <div className="space-y-6 xl:col-span-4">
            <div className="h-72 animate-pulse rounded-2xl bg-[#11141C]" />
            <div className="h-80 animate-pulse rounded-2xl bg-[#11141C]" />
          </div>
        </div>
      ) : !summary?.has_model ? (
        <section className="rounded-2xl border border-white/[0.08] bg-[#11141C] p-8 sm:p-10 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-[#B10036]/15 text-[#FB7185]">
            <Users className="h-6 w-6" />
          </div>
          <h2 className="mt-4 text-lg font-semibold text-white">
            Aucun joueur analysé pour {activeTenant.name}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#8B93A7]">
            Cette plateforme ne contient pas encore de liste de joueurs.
            Importez un fichier CSV pour repérer automatiquement ceux qui
            risquent de partir.
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-5 py-3 text-sm font-semibold text-white hover:bg-[#8E002B]"
            >
              <Upload className="h-4 w-4" />
              <span>Importer un fichier joueurs (.csv)</span>
            </button>
          </div>
        </section>
      ) : (
        /* Grille Bento 8 / 4 fidèle à CryptoSphere */
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          {/* COLONNE GAUCHE (8/12) */}
          <div className="space-y-6 xl:col-span-8">
            {/* 1. Trois cartes chiffres clés (Total joueurs & Risque de départ) */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5">
                <p className="text-xs font-medium text-[#8B93A7]">
                  Total des joueurs
                </p>
                <p className="mt-2 text-2xl sm:text-[1.75rem] font-semibold tracking-tight text-white tabular-nums">
                  {formatCount(totalPlayers)}
                </p>
                <p className="mt-2 text-xs text-[#6B7280]">
                  Base complète de la plateforme
                </p>
              </div>

              <div className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5">
                <p className="text-xs font-medium text-[#8B93A7]">
                  Risquent de partir
                </p>
                <p className="mt-2 text-2xl sm:text-[1.75rem] font-semibold tracking-tight text-white tabular-nums">
                  {formatCount(atRiskTotal)}
                </p>
                <p className="mt-2 text-xs text-amber-400">
                  {formatPct(atRiskTotal, totalPlayers)} du total · À recontacter
                </p>
              </div>

              <div className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5">
                <p className="text-xs font-medium text-[#8B93A7]">
                  Départs urgents
                </p>
                <p className="mt-2 text-2xl sm:text-[1.75rem] font-semibold tracking-tight text-white tabular-nums">
                  {formatCount(criticalCount)}
                </p>
                <p className="mt-2 text-xs text-[#FB7185]">
                  {formatPct(criticalCount, totalPlayers)} · Priorité immédiate
                </p>
              </div>
            </div>

            {/* 2. Carte Santé de la plateforme & Protection joueurs */}
            <section
              aria-label="Santé globale de vos joueurs"
              className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5 sm:p-6"
            >
              <div className="mb-4 flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold text-white">
                    Santé de vos joueurs
                  </h2>
                  <p className="text-xs text-[#8B93A7]">
                    Qui reste fidèle et qui peut recevoir vos messages
                  </p>
                </div>
                <span className="shrink-0 whitespace-nowrap rounded-full border border-white/[0.08] bg-white/[0.04] px-3 py-1 text-[11px] font-medium text-[#D1D5DB]">
                  {formatCount(personas.length)} profils suivis
                </span>
              </div>

              <div className="grid grid-cols-1 gap-6 md:grid-cols-12 md:items-center">
                {/* Carte visuelle sombre façon Wallet */}
                <div className="relative overflow-hidden rounded-2xl border border-white/[0.1] bg-gradient-to-br from-[#191C28] via-[#131622] to-[#260D17] p-5 md:col-span-7">
                  <div
                    aria-hidden="true"
                    className="pointer-events-none absolute -right-10 -bottom-10 h-40 w-40 rounded-full bg-[#B10036]/25 blur-2xl"
                  />

                  <div className="relative z-10 flex items-center justify-between">
                    <span className="text-xs font-semibold uppercase tracking-wider text-white/75">
                      {activeTenant.name}
                    </span>
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-400">
                      <span className="h-2 w-2 rounded-full bg-emerald-400" />
                      Suivi actif
                    </span>
                  </div>

                  <div className="relative z-10 mt-6">
                    <p className="text-xs text-white/60">Joueurs fidèles</p>
                    <div className="mt-1 flex items-baseline gap-3">
                      <span className="text-3xl font-semibold text-white tabular-nums">
                        {formatCount(lowCount)}
                      </span>
                      <span className="text-xs font-medium text-emerald-300">
                        ({formatPct(lowCount, totalPlayers)} stables)
                      </span>
                    </div>
                  </div>

                  {/* Barre proportionnelle 3 niveaux */}
                  <div className="relative z-10 mt-5">
                    <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-white/10">
                      <div
                        style={{
                          width: `${totalPlayers ? (lowCount / totalPlayers) * 100 : 0}%`,
                        }}
                        className="bg-emerald-500"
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
                    <div className="mt-2.5 flex flex-wrap items-center gap-4 text-[11px] text-white/75">
                      <span className="inline-flex items-center gap-1.5">
                        <span className="h-2 w-2 rounded-full bg-emerald-500" />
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

                {/* Colonne droite de la carte : joueurs contactables + switch protection */}
                <div className="space-y-4 md:col-span-5">
                  <div>
                    <p className="text-xs text-[#8B93A7]">Joueurs contactables</p>
                    <p className="mt-0.5 text-2xl font-semibold text-white tabular-nums">
                      {formatCount(eligibleCount)}
                    </p>
                  </div>

                  <div>
                    <p className="text-xs text-[#8B93A7]">
                      Protégés (pas de SMS promo)
                    </p>
                    <p className="mt-0.5 text-base font-medium text-[#D1D5DB] tabular-nums">
                      {formatCount(excludedRgCount)} joueurs
                    </p>
                  </div>

                  <div className="rounded-xl border border-white/[0.08] bg-white/[0.03] p-3">
                    <div className="flex items-center justify-between gap-3">
                      <span className="flex items-center gap-2 text-xs font-medium text-white">
                        <ShieldCheck className="h-4 w-4 text-emerald-400" />
                        Filtre Jeu Responsable
                      </span>
                      <button
                        type="button"
                        role="switch"
                        aria-checked={excludeRg}
                        aria-label="Activer le filtre Jeu Responsable"
                        onClick={() => void handleToggleExcludeRg()}
                        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-full transition-colors ${
                          excludeRg ? "bg-[#B10036]" : "bg-white/20"
                        }`}
                      >
                        <span
                          className={`inline-block h-4 w-4 transform rounded-full bg-white transition-transform ${
                            excludeRg ? "translate-x-6" : "translate-x-1"
                          }`}
                        />
                      </button>
                    </div>
                    <p className="mt-1.5 text-[11px] leading-relaxed text-[#8B93A7]">
                      {excludeRg
                        ? "Les joueurs en difficulté sont exclus des listes d'envoi."
                        : "Attention : tous les joueurs sont affichés, y compris protégés."}
                    </p>
                  </div>
                </div>
              </div>
            </section>

            {/* 3. Graphique clair et concret : Qui risque le plus de partir ? */}
            <section
              aria-label="Groupes de joueurs qui risquent le plus de partir"
              className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5 sm:p-6"
            >
              <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="text-base font-semibold text-white">
                    Qui risque le plus de partir ?
                  </h2>
                  <p className="text-xs text-[#8B93A7]">
                    Classement des groupes selon le nombre de joueurs à recontacter
                  </p>
                </div>

                {/* Sélecteur façon 1H 24H 1W */}
                <div className="inline-flex rounded-xl border border-white/[0.08] bg-[#0B0E14] p-1 text-xs">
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
                            ? "bg-[#1F2637] text-white"
                            : "text-[#8B93A7] hover:text-white"
                        }`}
                      >
                        {tab.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="space-y-4">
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
                          ? "border-[#B10036]/60 bg-[#B10036]/10"
                          : "border-white/[0.05] bg-white/[0.02] hover:border-white/[0.14]"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm">
                        <span className="font-medium text-white">
                          {row.persona}
                        </span>
                        <div className="flex items-center gap-3 text-xs">
                          <span className="text-[#8B93A7]">
                            Risque moyen :{" "}
                            <span className="font-medium text-white">
                              {row.avg_risk_pct.toFixed(1).replace(".", ",")} %
                            </span>
                          </span>
                          <span className="font-semibold text-[#FB7185] tabular-nums">
                            {formatCount(row.focusCount)} joueurs
                          </span>
                        </div>
                      </div>

                      <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                        <div
                          style={{ width: `${row.barPct}%` }}
                          className={`h-full rounded-full transition-all duration-300 ${
                            chartView === "moderate"
                              ? "bg-amber-400"
                              : "bg-gradient-to-r from-[#B10036] to-[#FB7185]"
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
            {/* 4. Préparer une campagne (style Quick Trade) */}
            <section
              aria-label="Préparer une campagne SMS"
              className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5 sm:p-6"
            >
              <div className="flex items-center justify-between gap-3">
                <h2 className="text-base font-semibold text-white">
                  Préparer une campagne
                </h2>
                <Link
                  href="/campaigns"
                  className="shrink-0 whitespace-nowrap text-xs font-medium text-[#FB7185] hover:underline"
                >
                  Ouvrir l&apos;outil
                </Link>
              </div>
              <p className="mt-1 text-xs text-[#8B93A7]">
                Choisissez qui vous voulez recontacter en premier
              </p>

              {/* 2 tuiles cliquables */}
              <div className="mt-4 grid grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setQuickFocus("Critique")}
                  className={`cursor-pointer rounded-xl border p-3.5 text-left transition-all ${
                    quickFocus === "Critique"
                      ? "border-[#B10036] bg-[#B10036]/15"
                      : "border-white/[0.08] bg-[#161B26] hover:border-white/20"
                  }`}
                >
                  <p className="text-[11px] font-medium text-[#FDA4AF]">
                    Départs urgents
                  </p>
                  <p className="mt-1 text-lg font-semibold text-white tabular-nums">
                    {formatCount(criticalCount)}
                  </p>
                  <p className="text-[11px] text-[#8B93A7]">Priorité haute</p>
                </button>

                <button
                  type="button"
                  onClick={() => setQuickFocus("Modéré")}
                  className={`cursor-pointer rounded-xl border p-3.5 text-left transition-all ${
                    quickFocus === "Modéré"
                      ? "border-amber-400/70 bg-amber-400/10"
                      : "border-white/[0.08] bg-[#161B26] hover:border-white/20"
                  }`}
                >
                  <p className="text-[11px] font-medium text-amber-300">
                    À surveiller
                  </p>
                  <p className="mt-1 text-lg font-semibold text-white tabular-nums">
                    {formatCount(moderateCount)}
                  </p>
                  <p className="text-[11px] text-[#8B93A7]">Prévention douce</p>
                </button>
              </div>

              {/* Filtre profil */}
              <div className="mt-4">
                <label
                  htmlFor="persona-filter"
                  className="mb-1.5 block text-xs font-medium text-[#D1D5DB]"
                >
                  Groupe de joueurs
                </label>
                <select
                  id="persona-filter"
                  value={selectedPersona}
                  onChange={(e) => void handlePersonaChange(e.target.value)}
                  className="w-full rounded-xl border border-white/[0.1] bg-[#0B0E14] px-3.5 py-2.5 text-xs sm:text-sm text-white focus:border-[#B10036] focus:outline-none"
                >
                  <option value="">Tous les profils</option>
                  {personas.map((p) => (
                    <option key={p.persona} value={p.persona}>
                      {p.persona}
                    </option>
                  ))}
                </select>
              </div>

              {/* Résumé prêts à contacter */}
              <div className="mt-4 flex items-center justify-between rounded-xl border border-white/[0.06] bg-white/[0.03] px-3.5 py-3">
                <span className="flex items-center gap-2 text-xs text-[#8B93A7]">
                  <UserCheck className="h-4 w-4 text-emerald-400" />
                  Personnes prêtes à recevoir un SMS
                </span>
                <span className="text-sm font-semibold text-white tabular-nums">
                  {formatCount(campaignEstimatedTargets)}
                </span>
              </div>

              <Link
                href={`/campaigns?risk=${encodeURIComponent(quickFocus)}${
                  selectedPersona
                    ? `&persona=${encodeURIComponent(selectedPersona)}`
                    : ""
                }`}
                className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-[#B10036] px-4 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.7)] transition-colors hover:bg-[#8E002B]"
              >
                <Sparkles className="h-4 w-4" />
                <span>Créer les SMS avec l&apos;IA</span>
                <ArrowRight className="h-4 w-4" />
              </Link>
            </section>

            {/* 5. Joueurs à contacter en priorité (style Recent Trades) */}
            <section
              aria-label="Joueurs à contacter en priorité"
              className="rounded-2xl border border-white/[0.07] bg-[#11141C] p-5 sm:p-6"
            >
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="text-base font-semibold text-white">
                    Joueurs à contacter
                  </h2>
                  <p className="text-xs text-[#8B93A7]">
                    {selectedPersona
                      ? selectedPersona
                      : "Les plus susceptibles de partir"}
                  </p>
                </div>
                {selectedPersona && (
                  <button
                    type="button"
                    onClick={() => void handlePersonaChange("")}
                    className="text-xs text-[#FB7185] hover:underline"
                  >
                    Tout voir
                  </button>
                )}
              </div>

              {targetsLoading ? (
                <div className="space-y-3">
                  <div className="h-14 animate-pulse rounded-xl bg-white/[0.04]" />
                  <div className="h-14 animate-pulse rounded-xl bg-white/[0.04]" />
                  <div className="h-14 animate-pulse rounded-xl bg-white/[0.04]" />
                </div>
              ) : filteredTargets.length === 0 ? (
                <p className="rounded-xl border border-white/[0.06] bg-white/[0.02] p-4 text-center text-xs text-[#8B93A7]">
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
                        className="flex items-center justify-between gap-3 rounded-xl border border-white/[0.05] bg-white/[0.02] px-3.5 py-3"
                      >
                        <div className="flex min-w-0 items-center gap-3">
                          <span
                            aria-hidden="true"
                            className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                              isUrgent
                                ? "bg-[#B10036]/20 text-[#FB7185]"
                                : "bg-amber-400/15 text-amber-300"
                            }`}
                          >
                            !
                          </span>
                          <div className="min-w-0">
                            <p className="truncate text-xs sm:text-sm font-semibold text-white">
                              {player.player_ref}
                            </p>
                            <p className="truncate text-[11px] text-[#8B93A7]">
                              {mainReason}
                            </p>
                          </div>
                        </div>

                        <div className="shrink-0 text-right">
                          <p
                            className={`text-xs sm:text-sm font-semibold tabular-nums ${
                              isUrgent ? "text-[#FB7185]" : "text-amber-300"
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
