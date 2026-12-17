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
  Download,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
  Upload,
  Users,
  X,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import {
  ApiError,
  downloadTargetsCsv,
  fetchChurnSummary,
  fetchChurnTargets,
  fetchWorkspaceContext,
  importPlayersCsv,
  trainChurnModel,
} from "@/lib/api";
import {
  translatePersona,
  translateReason,
  translateRiskLevel,
  useLanguage,
} from "@/lib/i18n";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type { ChurnSummary, ChurnTarget, WorkspaceContext } from "@/lib/types";

interface DashboardCounts {
  regular: number;
  moderate: number;
  urgent: number;
  neverContact: number;
}

interface DashboardCachePayload {
  context: WorkspaceContext;
  summary: ChurnSummary;
  targets: ChurnTarget[];
  totalMatching: number;
  counts: DashboardCounts;
}

type ListCategory = "regular" | "moderate" | "urgent" | "never_contact";

const PAGE_SIZE = 15;

export default function DashboardPage() {
  const router = useRouter();
  const { lang, locale, t } = useLanguage();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [session, setSession] = useState<StoredSession | null>(null);
  const [context, setContext] = useState<WorkspaceContext | null>(null);
  const [summary, setSummary] = useState<ChurnSummary | null>(null);

  const [category, setCategory] = useState<ListCategory>("moderate");
  const [selectedPersona, setSelectedPersona] = useState<string>("");
  const [searchInput, setSearchInput] = useState<string>("");
  const [activeSearch, setActiveSearch] = useState<string>("");
  const [pageOffset, setPageOffset] = useState<number>(0);

  const [targets, setTargets] = useState<ChurnTarget[]>([]);
  const [totalMatching, setTotalMatching] = useState<number>(0);
  const [categoryCounts, setCategoryCounts] = useState({
    regular: 0,
    moderate: 0,
    urgent: 0,
    neverContact: 0,
  });
  const [tabCounts, setTabCounts] = useState({
    regular: 0,
    moderate: 0,
    urgent: 0,
    neverContact: 0,
  });

  const [loading, setLoading] = useState<boolean>(true);
  const [targetsLoading, setTargetsLoading] = useState<boolean>(false);
  const [actionBusy, setActionBusy] = useState<boolean>(false);
  const [downloadingCsv, setDownloadingCsv] = useState<boolean>(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const formatCount = useCallback(
    (value: number) => value.toLocaleString(locale),
    [locale]
  );

  const formatPct = useCallback(
    (part: number, total: number) => {
      if (!total) return "0 %";
      const val = ((part / total) * 100).toFixed(1);
      return lang === "en" ? `${val}%` : `${val.replace(".", ",")} %`;
    },
    [lang]
  );

  const fetchActiveList = useCallback(
    async (
      slug: string,
      token: string,
      opts: { cat: ListCategory; persona: string; search: string; offset: number }
    ) => {
      const params =
        opts.cat === "never_contact"
          ? {
              excludeRg: false,
              onlyRg: true,
              persona: opts.persona || undefined,
              search: opts.search || undefined,
              limit: PAGE_SIZE,
              offset: opts.offset,
            }
          : opts.cat === "urgent"
            ? {
                excludeRg: true,
                onlyRg: false,
                riskLevel: "Critique",
                persona: opts.persona || undefined,
                search: opts.search || undefined,
                limit: PAGE_SIZE,
                offset: opts.offset,
              }
            : opts.cat === "regular"
              ? {
                  excludeRg: true,
                  onlyRg: false,
                  riskLevel: "Faible",
                  persona: opts.persona || undefined,
                  search: opts.search || undefined,
                  limit: PAGE_SIZE,
                  offset: opts.offset,
                }
              : {
                  excludeRg: true,
                  onlyRg: false,
                  riskLevel: "Modéré",
                  persona: opts.persona || undefined,
                  search: opts.search || undefined,
                  limit: PAGE_SIZE,
                  offset: opts.offset,
                };

      const res = await fetchChurnTargets(slug, token, params);
      setTargets(res.targets);
      setTotalMatching(res.total_matching);

      let resolvedCounts: DashboardCounts | null = null;
      if (res.tab_counts) {
        resolvedCounts = {
          regular: res.tab_counts.regular,
          moderate: res.tab_counts.moderate,
          urgent: res.tab_counts.urgent,
          neverContact: res.tab_counts.never_contact,
        };
        setTabCounts(resolvedCounts);
        if (!opts.persona && !opts.search) {
          setCategoryCounts(resolvedCounts);
        }
      }
      return { res, resolvedCounts };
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
    return { ws, churnSum };
  }, []);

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
      const cacheKey = `dashboard:${activeSession.tenant.slug}`;
      const cached = getCache<DashboardCachePayload>(cacheKey);
      if (cached) {
        setSession(activeSession);
        setContext(cached.context);
        setSummary(cached.summary);
        setTargets(cached.targets);
        setTotalMatching(cached.totalMatching);
        setCategoryCounts(cached.counts);
        setTabCounts(cached.counts);
        setLoading(false);
      }

      try {
        const { ws, churnSum } = await loadOverview(activeSession);
        if (cancelled) return;
        if (churnSum.has_model) {
          const { res, resolvedCounts } = await fetchActiveList(
            activeSession.tenant.slug,
            activeSession.token,
            {
              cat: "moderate",
              persona: "",
              search: "",
              offset: 0,
            }
          );
          if (cancelled) return;
          const countsToCache = resolvedCounts ?? {
            regular: 0,
            moderate: res.total_matching,
            urgent: 0,
            neverContact: 0,
          };
          setCache<DashboardCachePayload>(cacheKey, {
            context: ws,
            summary: churnSum,
            targets: res.targets,
            totalMatching: res.total_matching,
            counts: countsToCache,
          });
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
  }, [fetchActiveList, loadOverview, router]);

  const applyListFilter = useCallback(
    async (opts: {
      cat: ListCategory;
      persona: string;
      search: string;
      offset: number;
    }) => {
      if (!session || !summary?.has_model) return;
      setCategory(opts.cat);
      setSelectedPersona(opts.persona);
      setActiveSearch(opts.search);
      setPageOffset(opts.offset);
      setTargetsLoading(true);
      try {
        await fetchActiveList(session.tenant.slug, session.token, opts);
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 || err.status === 403)
        ) {
          clearSession();
          router.replace("/login");
          return;
        }
      } finally {
        setTargetsLoading(false);
      }
    },
    [fetchActiveList, router, session, summary?.has_model]
  );

  async function handleExportCsv() {
    if (!session || !summary?.has_model) return;
    setDownloadingCsv(true);
    setFeedback(null);
    try {
      const exportParams =
        category === "never_contact"
          ? {
              excludeRg: false,
              onlyRg: true,
              persona: selectedPersona || undefined,
              search: activeSearch || undefined,
            }
          : category === "urgent"
            ? {
                excludeRg: true,
                onlyRg: false,
                riskLevel: "Critique",
                persona: selectedPersona || undefined,
                search: activeSearch || undefined,
              }
            : category === "regular"
              ? {
                  excludeRg: true,
                  onlyRg: false,
                  riskLevel: "Faible",
                  persona: selectedPersona || undefined,
                  search: activeSearch || undefined,
                }
              : {
                  excludeRg: true,
                  onlyRg: false,
                  riskLevel: "Modéré",
                  persona: selectedPersona || undefined,
                  search: activeSearch || undefined,
                };
      const filename = await downloadTargetsCsv(
        session.tenant.slug,
        session.token,
        exportParams
      );
      setFeedback({
        type: "success",
        text: t(
          `Export CSV téléchargé : ${filename} (${formatCount(totalMatching)} joueurs).`,
          `CSV exported: ${filename} (${formatCount(totalMatching)} players).`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Impossible de télécharger le fichier CSV.",
                "Unable to download CSV file."
              ),
      });
    } finally {
      setDownloadingCsv(false);
    }
  }

  useEffect(() => {
    if (loading || !summary?.has_model) return;
    const trimmed = searchInput.trim();
    if (trimmed === activeSearch) return;
    const timer = window.setTimeout(() => {
      void applyListFilter({
        cat: category,
        persona: selectedPersona,
        search: trimmed,
        offset: 0,
      });
    }, 350);
    return () => window.clearTimeout(timer);
  }, [
    activeSearch,
    applyListFilter,
    category,
    loading,
    searchInput,
    selectedPersona,
    summary?.has_model,
  ]);

  async function handleRetrain() {
    if (!session) return;
    setActionBusy(true);
    setFeedback(null);
    try {
      const trained = await trainChurnModel(
        session.tenant.slug,
        session.token
      );
      invalidateCache(`dashboard:${session.tenant.slug}`);
      invalidateCache(`campaigns:${session.tenant.slug}`);
      const { ws, churnSum } = await loadOverview(session);
      if (churnSum.has_model) {
        const { res, resolvedCounts } = await fetchActiveList(
          session.tenant.slug,
          session.token,
          {
            cat: category,
            persona: selectedPersona,
            search: activeSearch,
            offset: 0,
          }
        );
        setPageOffset(0);
        if (!selectedPersona && !activeSearch && resolvedCounts) {
          setCache<DashboardCachePayload>(`dashboard:${session.tenant.slug}`, {
            context: ws,
            summary: churnSum,
            targets: res.targets,
            totalMatching: res.total_matching,
            counts: resolvedCounts,
          });
        }
      }
      setFeedback({
        type: "success",
        text: t(
          `Analyse recalculée : ${formatCount(trained.scored_players_count)} joueurs évalués.`,
          `Analysis refreshed: ${formatCount(trained.scored_players_count)} players scored.`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Impossible de recalculer les risques pour cette plateforme.",
                "Unable to recalculate churn risks for this platform."
              ),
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
      invalidateCache(`dashboard:${session.tenant.slug}`);
      invalidateCache(`campaigns:${session.tenant.slug}`);
      const { ws, churnSum } = await loadOverview(session);
      if (churnSum.has_model) {
        const { res, resolvedCounts } = await fetchActiveList(
          session.tenant.slug,
          session.token,
          {
            cat: category,
            persona: selectedPersona,
            search: activeSearch,
            offset: 0,
          }
        );
        setPageOffset(0);
        if (!selectedPersona && !activeSearch && resolvedCounts) {
          setCache<DashboardCachePayload>(`dashboard:${session.tenant.slug}`, {
            context: ws,
            summary: churnSum,
            targets: res.targets,
            totalMatching: res.total_matching,
            counts: resolvedCounts,
          });
        }
      }
      setFeedback({
        type: "success",
        text: t(
          `Fichier importé (${formatCount(imported.rows_imported)} lignes) et liste de joueurs mise à jour.`,
          `File imported (${formatCount(imported.rows_imported)} rows) and player list updated.`
        ),
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Erreur lors de l'import du fichier CSV.",
                "Error importing CSV file."
              ),
      });
    } finally {
      setActionBusy(false);
    }
  }

  function handleSearchSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void applyListFilter({
      cat: category,
      persona: selectedPersona,
      search: searchInput.trim(),
      offset: 0,
    });
  }

  function handleClearSearch() {
    setSearchInput("");
    if (activeSearch) {
      void applyListFilter({
        cat: category,
        persona: selectedPersona,
        search: "",
        offset: 0,
      });
    }
  }

  const activeTenant = context?.tenant ?? session?.tenant;
  const activeUser = context?.user ?? session?.user;

  const totalPlayers = summary?.totals.total_players ?? 0;
  const stableCount = Math.max(
    0,
    (summary?.totals.eligible_marketing ?? 0) -
      categoryCounts.moderate -
      categoryCounts.urgent
  );
  const personas = useMemo(() => summary?.by_persona ?? [], [summary]);

  if (!session || !activeTenant || !activeUser) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        {t("Chargement de votre espace...", "Loading your workspace...")}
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

      {/* En-tête */}
      <div className="mb-7 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            {t("Bonjour, Manager", "Hello, Manager")}
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            {t(
              `Suivez vos joueurs sur «${activeTenant.name}» et repérez ceux qui risquent de partir.`,
              `Track players on "${activeTenant.name}" and spot those at risk of churning.`
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={actionBusy}
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm font-medium text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors hover:border-[#9CA3AF] hover:bg-[#F9FAFB] disabled:opacity-60"
          >
            <Upload className="h-4 w-4 text-[#4B5563]" />
            <span>{t("Importer joueurs (.csv)", "Import players (.csv)")}</span>
          </button>

          <button
            type="button"
            disabled={actionBusy}
            onClick={() => void handleRetrain()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2.5 text-xs sm:text-sm font-medium text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors hover:border-[#9CA3AF] hover:bg-[#F9FAFB] disabled:opacity-60"
          >
            {actionBusy ? (
              <Loader2 className="h-4 w-4 animate-spin text-[#B10036]" />
            ) : (
              <RefreshCw className="h-4 w-4 text-[#4B5563]" />
            )}
            <span>{t("Recalculer les risques", "Recalculate risks")}</span>
          </button>

          <Link
            href={`/campaigns?mode=new&persona=${encodeURIComponent(
              selectedPersona || "ALL"
            )}&risk=${encodeURIComponent(
              category === "moderate" ? "Modéré" : "Critique"
            )}`}
            className="inline-flex items-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs sm:text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B]"
          >
            <Sparkles className="h-4 w-4" />
            <span>{t("Créer une campagne SMS", "Create SMS campaign")}</span>
            <ArrowRight className="h-4 w-4" />
          </Link>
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
            {t(
              `Aucun joueur analysé pour ${activeTenant.name}`,
              `No players analyzed for ${activeTenant.name}`
            )}
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-[#6B7280]">
            {t(
              "Cette plateforme ne contient pas encore de liste de joueurs. Importez un fichier CSV pour repérer automatiquement ceux qui risquent de partir.",
              "This platform has no player dataset yet. Import a CSV file to automatically identify players at risk of leaving."
            )}
          </p>
          <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              disabled={actionBusy}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-5 py-3 text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] hover:bg-[#8E002B]"
            >
              <Upload className="h-4 w-4" />
              <span>
                {t("Importer un fichier joueurs (.csv)", "Import a player file (.csv)")}
              </span>
            </button>
          </div>
        </section>
      ) : (
        <>
          {/* 4 Cartes chiffres clés */}
          <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "regular",
                  persona: selectedPersona,
                  search: activeSearch,
                  offset: 0,
                })
              }
              className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
                category === "regular"
                  ? "border-emerald-600 ring-1 ring-emerald-600/15"
                  : "border-[#E5E7EB] hover:border-[#D1D5DB]"
              }`}
            >
              <p className="text-xs font-medium text-[#6B7280]">
                {t("Total des joueurs", "Total players")}
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
                {formatCount(totalPlayers)}
              </p>
              <p className="mt-2 text-xs text-emerald-700">
                {t(
                  `dont ${formatCount(categoryCounts.regular || stableCount)} joueurs réguliers stables`,
                  `including ${formatCount(categoryCounts.regular || stableCount)} stable regular players`
                )}
              </p>
            </button>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "moderate",
                  persona: selectedPersona,
                  search: activeSearch,
                  offset: 0,
                })
              }
              className={`cursor-pointer rounded-2xl border bg-white p-5 text-left shadow-[0_1px_3px_rgba(18,18,21,0.04)] transition-colors ${
                category === "moderate"
                  ? "border-[#121215] ring-1 ring-[#121215]/10"
                  : "border-[#E5E7EB] hover:border-[#D1D5DB]"
              }`}
            >
              <p className="text-xs font-medium text-[#6B7280]">
                {t("À surveiller (risque modéré)", "To monitor (moderate risk)")}
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#121215] tabular-nums">
                {formatCount(categoryCounts.moderate)}
              </p>
              <p className="mt-2 text-xs font-medium text-amber-700">
                {formatPct(categoryCounts.moderate, totalPlayers)} ·{" "}
                {t("Prévention douce", "Early retention")}
              </p>
            </button>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "urgent",
                  persona: selectedPersona,
                  search: activeSearch,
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
                {t("Départs urgents", "Urgent departures")}
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#B10036] tabular-nums">
                {formatCount(categoryCounts.urgent)}
              </p>
              <p className="mt-2 text-xs font-medium text-[#B10036]">
                {formatPct(categoryCounts.urgent, totalPlayers)} ·{" "}
                {t("Action rapide", "Priority action")}
              </p>
            </button>

            <button
              type="button"
              onClick={() =>
                void applyListFilter({
                  cat: "never_contact",
                  persona: selectedPersona,
                  search: activeSearch,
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
                {t("À ne jamais contacter", "Do not contact")}
              </p>
              <p className="mt-2 font-serif text-3xl font-semibold tracking-tight text-[#374151] tabular-nums">
                {formatCount(categoryCounts.neverContact)}
              </p>
              <p className="mt-2 text-xs font-medium text-[#6B7280]">
                {formatPct(categoryCounts.neverContact, totalPlayers)} ·{" "}
                {t("Bloqués Jeu Responsable", "Responsible Gaming block")}
              </p>
            </button>
          </div>

          {/* Tableau pleine largeur */}
          <section
            aria-label={t("Listes de joueurs par catégorie", "Player lists by category")}
            className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]"
          >
            <div className="flex flex-col gap-4 border-b border-[#E5E7EB] pb-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                <div>
                  <h2 className="font-serif text-xl font-semibold text-[#121215]">
                    {t("Listes des joueurs", "Player lists")}
                  </h2>
                  <p className="text-xs text-[#6B7280]">
                    {category === "regular" &&
                      t(
                        "Joueurs réguliers et stables (risque faible) : base fidèle à valoriser sans sur-sollicitation.",
                        "Regular and stable players (low risk): loyal base to appreciate without over-messaging."
                      )}
                    {category === "moderate" &&
                      t(
                        "Joueurs contactables à risque modéré : montrent des premiers signes de baisse d'activité.",
                        "Contactable moderate-risk players: showing early signs of reduced activity."
                      )}
                    {category === "urgent" &&
                      t(
                        "Joueurs contactables à risque critique : à recontacter en priorité absolue.",
                        "Contactable high-risk players: top priority for immediate outreach."
                      )}
                    {category === "never_contact" &&
                      t(
                        "Joueurs protégés (Jeu Responsable) : automatiquement retirés de tous vos SMS et exports Excel.",
                        "Protected players (Responsible Gaming): automatically excluded from all SMS and Excel exports."
                      )}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <form
                    onSubmit={handleSearchSubmit}
                    className="relative flex items-center"
                  >
                    <Search
                      aria-hidden="true"
                      className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[#6B7280]"
                    />
                    <input
                      type="text"
                      value={searchInput}
                      onChange={(e) => setSearchInput(e.target.value)}
                      placeholder={t(
                        "Chercher un ID ou motif...",
                        "Search ID or reason..."
                      )}
                      aria-label={t(
                        "Chercher un ID joueur ou motif",
                        "Search player ID or reason"
                      )}
                      className="w-52 sm:w-60 rounded-xl border border-[#D1D5DB] bg-[#F9FAFB] py-2 pl-8 pr-8 text-xs text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
                    />
                    {searchInput && (
                      <button
                        type="button"
                        onClick={handleClearSearch}
                        aria-label={t("Effacer la recherche", "Clear search")}
                        className="absolute right-2 rounded p-0.5 text-[#6B7280] hover:text-[#121215]"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </form>

                  <select
                    aria-label={t(
                      "Filtrer par groupe de joueurs",
                      "Filter by player profile"
                    )}
                    value={selectedPersona}
                    onChange={(e) =>
                      void applyListFilter({
                        cat: category,
                        persona: e.target.value,
                        search: activeSearch,
                        offset: 0,
                      })
                    }
                    className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
                  >
                    <option value="">
                      {t("Tous les profils", "All profiles")}
                    </option>
                    {personas.map((p) => (
                      <option key={p.persona} value={p.persona}>
                        {translatePersona(p.persona, lang)}
                      </option>
                    ))}
                  </select>

                  <button
                    type="button"
                    disabled={downloadingCsv || totalMatching === 0}
                    onClick={() => void handleExportCsv()}
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs font-semibold text-[#121215] shadow-[0_1px_2px_rgba(18,18,21,0.04)] transition-colors hover:border-[#B10036] hover:text-[#B10036] disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {downloadingCsv ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                    <span>{t("Télécharger CSV", "Download CSV")}</span>
                  </button>
                </div>
              </div>

              {(selectedPersona || activeSearch) && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E5E7EB] bg-[#FCFBFA] px-3.5 py-2 text-xs text-[#4B5563]">
                  <span>
                    {t("Compteurs mis à jour pour :", "Counts updated for:")}{" "}
                    <strong className="text-[#121215]">
                      {[
                        selectedPersona
                          ? translatePersona(selectedPersona, lang)
                          : t("Tous les profils", "All profiles"),
                        activeSearch
                          ? t(`recherche «${activeSearch}»`, `search "${activeSearch}"`)
                          : "",
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </strong>
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      setSearchInput("");
                      void applyListFilter({
                        cat: category,
                        persona: "",
                        search: "",
                        offset: 0,
                      });
                    }}
                    className="font-semibold text-[#B10036] hover:underline"
                  >
                    {t("Réinitialiser", "Reset")}
                  </button>
                </div>
              )}

              {/* 4 Onglets mutuellement exclusifs */}
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() =>
                    void applyListFilter({
                      cat: "regular",
                      persona: selectedPersona,
                      search: activeSearch,
                      offset: 0,
                    })
                  }
                  className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                    category === "regular"
                      ? "bg-emerald-700 text-white"
                      : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                  }`}
                >
                  <span>{t("Joueurs réguliers", "Regular players")}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                      category === "regular"
                        ? "bg-white/20 text-white"
                        : "bg-white text-emerald-700"
                    }`}
                  >
                    {formatCount(tabCounts.regular)}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    void applyListFilter({
                      cat: "moderate",
                      persona: selectedPersona,
                      search: activeSearch,
                      offset: 0,
                    })
                  }
                  className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                    category === "moderate"
                      ? "bg-[#121215] text-white"
                      : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                  }`}
                >
                  <span>{t("À surveiller", "To monitor")}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                      category === "moderate"
                        ? "bg-white/15 text-white"
                        : "bg-white text-[#121215]"
                    }`}
                  >
                    {formatCount(tabCounts.moderate)}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    void applyListFilter({
                      cat: "urgent",
                      persona: selectedPersona,
                      search: activeSearch,
                      offset: 0,
                    })
                  }
                  className={`inline-flex cursor-pointer items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-colors ${
                    category === "urgent"
                      ? "bg-[#B10036] text-white"
                      : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                  }`}
                >
                  <span>{t("Départs urgents", "Urgent departures")}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                      category === "urgent"
                        ? "bg-white/20 text-white"
                        : "bg-white text-[#B10036]"
                    }`}
                  >
                    {formatCount(tabCounts.urgent)}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() =>
                    void applyListFilter({
                      cat: "never_contact",
                      persona: selectedPersona,
                      search: activeSearch,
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
                  <span>{t("À ne jamais contacter", "Do not contact")}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] tabular-nums ${
                      category === "never_contact"
                        ? "bg-white/15 text-white"
                        : "bg-white text-[#374151]"
                    }`}
                  >
                    {formatCount(tabCounts.neverContact)}
                  </span>
                </button>
              </div>
            </div>

            {targetsLoading ? (
              <div className="mt-4 space-y-2.5">
                <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
                <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
              </div>
            ) : targets.length === 0 ? (
              <p className="mt-6 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] p-6 text-center text-xs text-[#6B7280]">
                {t(
                  "Aucun joueur trouvé avec ces critères.",
                  "No players found matching these filters."
                )}
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[640px] border-collapse text-left text-xs sm:text-[13px]">
                  <thead>
                    <tr className="border-b border-[#E5E7EB] text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                      <th className="py-2.5 pr-4">
                        {t("Joueur & profil", "Player & profile")}
                      </th>
                      <th className="py-2.5 px-3">
                        {category === "never_contact"
                          ? t("Règle d'envoi", "Messaging rule")
                          : t("Risque de départ", "Churn risk")}
                      </th>
                      <th className="py-2.5 px-3">
                        {category === "never_contact"
                          ? t("Niveau interne", "Internal level")
                          : category === "urgent"
                            ? t("Absence & paiements", "Absence & payments")
                            : category === "regular"
                              ? t("Activité & mise moy.", "Activity & avg bet")
                              : t("Inactivité", "Inactivity")}
                      </th>
                      <th className="py-2.5 pl-3">
                        {category === "never_contact"
                          ? t("Signaux observés", "Observed signals")
                          : category === "urgent"
                            ? t("Raisons détaillées", "Detailed reasons")
                            : category === "regular"
                              ? t("Profil de stabilité", "Stability signal")
                              : t("Raison principale", "Main reason")}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F3F4F6]">
                    {targets.map((player) => {
                      const isCrit = player.risk_level === "Critique";
                      const pctFormatted =
                        lang === "en"
                          ? `${player.churn_risk_pct.toFixed(1)}%`
                          : `${player.churn_risk_pct.toFixed(1).replace(".", ",")} %`;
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
                              {translatePersona(player.persona, lang)}
                            </p>
                          </td>

                          <td className="py-3 px-3 whitespace-nowrap">
                            {category === "never_contact" ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-[#121215] px-2.5 py-1 text-[11px] font-semibold text-white">
                                <Ban className="h-3 w-3 text-[#FB7185]" />
                                {t("Ne jamais contacter", "Do not contact")}
                              </span>
                            ) : (
                              <span
                                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold tabular-nums ${
                                  isCrit
                                    ? "bg-[#B10036]/10 text-[#B10036]"
                                    : player.risk_level === "Faible"
                                      ? "bg-emerald-50 text-emerald-700"
                                      : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                {translateRiskLevel(player.risk_level, lang)} ·{" "}
                                {pctFormatted}
                              </span>
                            )}
                          </td>

                          <td className="py-3 px-3 whitespace-nowrap text-xs text-[#374151]">
                            {category === "never_contact" ? (
                              <span className="font-medium tabular-nums">
                                {translateRiskLevel(player.risk_level, lang)} (
                                {pctFormatted})
                              </span>
                            ) : (
                              <>
                                <p className="font-medium tabular-nums">
                                  {Math.round(player.days_since_last_activity)}{" "}
                                  {t("j sans pari", "d without bet")}
                                </p>
                                {category === "urgent" && (
                                  <p className="text-[11px] text-[#6B7280]">
                                    {player.payment_failures}{" "}
                                    {t("échec(s)", "failure(s)")} ·{" "}
                                    {player.payment_method}
                                  </p>
                                )}
                                {category === "regular" && (
                                  <p className="text-[11px] text-[#6B7280] tabular-nums">
                                    ${player.avg_bet_usd.toFixed(0)}{" "}
                                    {t("mise moy.", "avg bet")}
                                  </p>
                                )}
                              </>
                            )}
                          </td>

                          <td className="py-3 pl-3 text-xs text-[#4B5563]">
                            {category === "never_contact" ? (
                              <span>
                                {(player.top_reasons || [])
                                  .slice(0, 2)
                                  .map((r) => translateReason(r, lang))
                                  .join(" · ") ||
                                  t("Drapeau Jeu Responsable", "Responsible Gaming flag")}{" "}
                                —{" "}
                                <strong className="text-[#121215]">
                                  {t("Bloqué des SMS & Excel", "Blocked from SMS & Excel")}
                                </strong>
                              </span>
                            ) : category === "urgent" ? (
                              <span>
                                {(player.top_reasons || [])
                                  .slice(0, 2)
                                  .map((r) => translateReason(r, lang))
                                  .join(" · ") ||
                                  t("Baisse d'activité marquée", "Sharp drop in activity")}
                              </span>
                            ) : category === "regular" ? (
                              <span>
                                {player.top_reasons?.[0]
                                  ? translateReason(player.top_reasons[0], lang)
                                  : t(
                                      "Activité régulière et stable",
                                      "Steady, regular activity"
                                    )}
                              </span>
                            ) : (
                              <span>
                                {player.top_reasons?.[0]
                                  ? translateReason(player.top_reasons[0], lang)
                                  : t("Baisse d'activité récente", "Recent activity drop")}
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

            {totalMatching > 0 && (
              <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-[#E5E7EB] pt-4 text-xs text-[#6B7280]">
                <span>
                  {t("Affichage", "Showing")}{" "}
                  <strong className="text-[#121215]">
                    {formatCount(startIndex)}–{formatCount(endIndex)}
                  </strong>{" "}
                  {t("sur", "of")}{" "}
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
                        search: activeSearch,
                        offset: Math.max(0, pageOffset - PAGE_SIZE),
                      })
                    }
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    <ChevronLeft className="h-3.5 w-3.5" />
                    {t("Précédent", "Previous")}
                  </button>
                  <button
                    type="button"
                    disabled={!canNext || targetsLoading}
                    onClick={() =>
                      void applyListFilter({
                        cat: category,
                        persona: selectedPersona,
                        search: activeSearch,
                        offset: pageOffset + PAGE_SIZE,
                      })
                    }
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
                  >
                    {t("Suivant", "Next")}
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            )}
          </section>
        </>
      )}
    </AppShell>
  );
}
