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
  Sparkles,
  Upload,
  Users,
} from "lucide-react";

import {
  DashboardKpiCards,
  type ListCategory,
} from "@/components/dashboard/DashboardKpiCards";
import { PlayersListTable } from "@/components/dashboard/PlayersListTable";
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
import { useLanguage } from "@/lib/i18n";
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
          <DashboardKpiCards
            totalPlayers={totalPlayers}
            stableCount={stableCount}
            category={category}
            counts={categoryCounts}
            formatCount={formatCount}
            formatPct={formatPct}
            onSelectCategory={(cat) =>
              void applyListFilter({
                cat,
                persona: selectedPersona,
                search: activeSearch,
                offset: 0,
              })
            }
          />

          <PlayersListTable
            category={category}
            personas={personas}
            selectedPersona={selectedPersona}
            searchInput={searchInput}
            activeSearch={activeSearch}
            tabCounts={tabCounts}
            targets={targets}
            totalMatching={totalMatching}
            pageOffset={pageOffset}
            pageSize={PAGE_SIZE}
            targetsLoading={targetsLoading}
            downloadingCsv={downloadingCsv}
            formatCount={formatCount}
            onSearchInputChange={setSearchInput}
            onSearchSubmit={handleSearchSubmit}
            onClearSearch={handleClearSearch}
            onChangePersona={(persona) =>
              void applyListFilter({
                cat: category,
                persona,
                search: activeSearch,
                offset: 0,
              })
            }
            onChangeCategory={(cat) =>
              void applyListFilter({
                cat,
                persona: selectedPersona,
                search: activeSearch,
                offset: 0,
              })
            }
            onResetFilters={() => {
              setSearchInput("");
              void applyListFilter({
                cat: category,
                persona: "",
                search: "",
                offset: 0,
              });
            }}
            onExportCsv={() => void handleExportCsv()}
            onPaginate={(nextOffset) =>
              void applyListFilter({
                cat: category,
                persona: selectedPersona,
                search: activeSearch,
                offset: nextOffset,
              })
            }
          />
        </>
      )}
    </AppShell>
  );
}
