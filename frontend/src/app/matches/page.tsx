"use client";

/**
 * CONTEXTE DE LA PAGE `/matches` (Matchs, Scores & Cotes via The Odds API) :
 * - Ce que fait l'utilisateur : filtre les matchs en direct / à venir / terminés,
 *   recherche une équipe ou une ligue, et synchronise les cotes officielles.
 * - Routes backend appelées :
 *   - `GET /workspace/{slug}/market` (matchs, scores et cotes 1 / X / 2).
 *   - `GET /workspace/{slug}/market/sports` (compétitions actives en cache 20 min).
 *   - `POST /workspace/{slug}/scrape` (bouton « Tout synchroniser » / « Actualiser le direct »).
 * - En cas d'absence de nouveaux matchs, vérifier `ODDS_API_KEY` et les crédits API.
 */

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  Globe,
  Loader2,
  Radio,
  RefreshCw,
  Search,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import { MatchesTable } from "@/components/matches/MatchesTable";
import {
  ApiError,
  fetchActiveSportsCatalog,
  fetchMarketSnapshot,
  refreshSportsFeed,
} from "@/lib/api";
import { translateSportGroup, useLanguage } from "@/lib/i18n";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type { ActiveSportItem, MarketMatch, OddsApiQuota } from "@/lib/types";

interface MatchesCachePayload {
  matches: MarketMatch[];
  sportsCatalog: ActiveSportItem[];
  quota: OddsApiQuota | null;
}

type StatusFilter = "all" | "live" | "upcoming" | "finished";

const PAGE_SIZE = 60;

function formatOdd(val: number | null): string {
  if (val === null || val === undefined) return "—";
  return Number(val).toFixed(2);
}

function getLiveElapsedMinutes(m: MarketMatch, nowMs: number | null): number | null {
  if (m.match_status !== "live") return null;
  if (nowMs !== null && m.kickoff_at_utc) {
    const kickoffMs = Date.parse(m.kickoff_at_utc);
    if (!Number.isNaN(kickoffMs) && kickoffMs <= nowMs) {
      return Math.max(1, Math.floor((nowMs - kickoffMs) / 60000));
    }
  }
  return typeof m.elapsed_minutes_est === "number" ? m.elapsed_minutes_est : null;
}

function inferMatchGroup(m: MarketMatch): string {
  const raw = m.pre_match_stats?.sport_group;
  if (typeof raw === "string" && raw.trim()) return raw.trim();
  const key =
    typeof m.pre_match_stats?.sport_key === "string" ? m.pre_match_stats.sport_key : "";
  if (key.startsWith("soccer_")) return "Football";
  if (key.startsWith("basketball_") || m.competition === "NBA") return "Basketball";
  if (key.startsWith("americanfootball_")) return "Football américain";
  if (key.startsWith("icehockey_")) return "Hockey sur glace";
  if (key.startsWith("mma_")) return "MMA";
  if (key.startsWith("boxing_")) return "Boxe";
  if (key.startsWith("rugby")) return "Rugby";
  if (key.startsWith("cricket_")) return "Cricket";
  if (key.startsWith("handball_")) return "Handball";
  return "Autres sports";
}

export default function MatchesPage() {
  const router = useRouter();
  const { lang, locale, t } = useLanguage();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [matches, setMatches] = useState<MarketMatch[]>([]);
  const [sportsCatalog, setSportsCatalog] = useState<ActiveSportItem[]>([]);
  const [quota, setQuota] = useState<OddsApiQuota | null>(null);

  const [loading, setLoading] = useState<boolean>(true);
  const [syncingMode, setSyncingMode] = useState<string | null>(null);

  const [selectedGroup, setSelectedGroup] = useState<string>("Tous");
  const [selectedLeague, setSelectedLeague] = useState<string>("Toutes");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [teamQuery, setTeamQuery] = useState<string>("");
  const [visibleLimit, setVisibleLimit] = useState<number>(PAGE_SIZE);
  const [nowMs, setNowMs] = useState<number | null>(null);

  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const formatKickoff = useCallback(
    (iso: string | null) => {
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

  const formatScoreTime = useCallback(
    (iso: string | null) => {
      if (!iso) return null;
      const parsed = new Date(iso);
      if (Number.isNaN(parsed.getTime())) return null;
      return parsed.toLocaleTimeString(locale, {
        hour: "2-digit",
        minute: "2-digit",
      });
    },
    [locale]
  );

  const reloadAllData = useCallback(async (activeSession: StoredSession) => {
    const cacheKey = `matches:${activeSession.tenant.slug}`;
    const marketRes = await fetchMarketSnapshot(
      activeSession.tenant.slug,
      activeSession.token,
      1500
    );
    const nextMatches = marketRes.matches ?? [];
    setSession(activeSession);
    setMatches(nextMatches);
    const existing = getCache<MatchesCachePayload>(cacheKey);
    setCache<MatchesCachePayload>(cacheKey, {
      matches: nextMatches,
      sportsCatalog: existing?.sportsCatalog ?? [],
      quota: existing?.quota ?? null,
    });

    void fetchActiveSportsCatalog(activeSession.tenant.slug, activeSession.token)
      .then((catalogRes) => {
        if (!catalogRes) return;
        const nextSports = catalogRes.sports ?? [];
        const nextQuota = catalogRes.quota ?? null;
        setSportsCatalog(nextSports);
        if (nextQuota) setQuota(nextQuota);
        setCache<MatchesCachePayload>(cacheKey, {
          matches: nextMatches,
          sportsCatalog: nextSports,
          quota: nextQuota,
        });
      })
      .catch(() => null);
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

      const cacheKey = `matches:${activeSession.tenant.slug}`;
      const cached = getCache<MatchesCachePayload>(cacheKey);
      if (cached) {
        setSession(activeSession);
        setMatches(cached.matches);
        setSportsCatalog(cached.sportsCatalog);
        if (cached.quota) setQuota(cached.quota);
        setLoading(false);
      }

      // Catalogue des ligues en tâche de fond non bloquante (ne retarde jamais l'affichage des matchs)
      void fetchActiveSportsCatalog(activeSession.tenant.slug, activeSession.token)
        .then((catalogRes) => {
          if (cancelled || !catalogRes) return;
          const nextSports = catalogRes.sports ?? [];
          const nextQuota = catalogRes.quota ?? null;
          setSportsCatalog(nextSports);
          if (nextQuota) setQuota(nextQuota);
          const cur = getCache<MatchesCachePayload>(cacheKey);
          setCache<MatchesCachePayload>(cacheKey, {
            matches: cur?.matches ?? [],
            sportsCatalog: nextSports,
            quota: nextQuota,
          });
        })
        .catch(() => null);

      try {
        const marketRes = await fetchMarketSnapshot(
          activeSession.tenant.slug,
          activeSession.token,
          1500
        );
        if (!cancelled) {
          const nextMatches = marketRes.matches ?? [];
          setSession(activeSession);
          setMatches(nextMatches);
          const cur = getCache<MatchesCachePayload>(cacheKey);
          setCache<MatchesCachePayload>(cacheKey, {
            matches: nextMatches,
            sportsCatalog: cur?.sportsCatalog ?? [],
            quota: cur?.quota ?? null,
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
                : "Impossible de charger les matchs.",
          });
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void init(stored);
    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, 30000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [router]);

  async function handleSync(mode: "fast" | "full" | "all", sportKey?: string) {
    if (!session) return;
    setSyncingMode(sportKey || mode);
    setFeedback(null);
    try {
      const res = await refreshSportsFeed(
        session.tenant.slug,
        session.token,
        mode,
        sportKey
      );
      invalidateCache(`matches:${session.tenant.slug}`);
      invalidateCache(`campaigns-matches:${session.tenant.slug}`);
      await reloadAllData(session);
      if (res.quota) {
        setQuota(res.quota);
      }
      const modeLabel = sportKey
        ? t(
            `Compétition actualisée (${res.collected_counts.matches} matchs reçus)`,
            `Competition refreshed (${res.collected_counts.matches} matches received)`
          )
        : mode === "fast"
          ? t(
              `Flux en direct actualisé (${res.collected_counts.matches} matchs imminents/live)`,
              `Live feed refreshed (${res.collected_counts.matches} live/imminent matches)`
            )
          : mode === "all"
            ? t(
                `Synchronisation globale terminée (${res.collected_counts.matches} matchs récupérés)`,
                `Full sync complete (${res.collected_counts.matches} matches fetched)`
              )
            : t(
                `Grands championnats actualisés (${res.collected_counts.matches} matchs reçus)`,
                `Top leagues refreshed (${res.collected_counts.matches} matches received)`
              );
      const quotaSuffix =
        res.quota?.remaining !== null && res.quota?.remaining !== undefined
          ? t(
              ` — ${res.quota.remaining} crédits API restants ce mois.`,
              ` — ${res.quota.remaining} API credits left this month.`
            )
          : ".";
      setFeedback({
        type: "success",
        text: `${modeLabel} · ${res.stored_counts.matches} ${t(
          "matchs en base",
          "matches stored"
        )}${quotaSuffix}`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : t(
                "Échec de l'actualisation The Odds API.",
                "Failed to refresh The Odds API."
              ),
      });
    } finally {
      setSyncingMode(null);
    }
  }

  const groupTabs = useMemo(() => {
    const counts = new Map<string, number>();
    for (const m of matches) {
      const grp = inferMatchGroup(m);
      counts.set(grp, (counts.get(grp) ?? 0) + 1);
    }
    for (const sp of sportsCatalog) {
      if (sp.group_fr && !counts.has(sp.group_fr)) {
        counts.set(sp.group_fr, 0);
      }
    }
    const sorted = Array.from(counts.entries()).sort((a, b) => {
      if (b[1] !== a[1]) return b[1] - a[1];
      return a[0].localeCompare(b[0]);
    });
    return [
      { label: "Tous", count: matches.length },
      ...sorted.map(([label, count]) => ({ label, count })),
    ];
  }, [matches, sportsCatalog]);

  const leagueOptions = useMemo(() => {
    const byTitle = new Map<
      string,
      { title: string; count: number; sportKey: string | null }
    >();

    for (const sp of sportsCatalog) {
      if (selectedGroup !== "Tous" && sp.group_fr !== selectedGroup) {
        continue;
      }
      byTitle.set(sp.title, {
        title: sp.title,
        count: sp.loaded_matches,
        sportKey: sp.key,
      });
    }

    for (const m of matches) {
      const grp = inferMatchGroup(m);
      if (selectedGroup !== "Tous" && grp !== selectedGroup) {
        continue;
      }
      const prev = byTitle.get(m.competition);
      const mKey =
        typeof m.pre_match_stats?.sport_key === "string"
          ? m.pre_match_stats.sport_key
          : prev?.sportKey ?? null;
      byTitle.set(m.competition, {
        title: m.competition,
        count: (prev?.count ?? 0) + (prev ? 0 : 1),
        sportKey: mKey,
      });
    }

    const exactMatchCounts = new Map<string, number>();
    for (const m of matches) {
      exactMatchCounts.set(m.competition, (exactMatchCounts.get(m.competition) ?? 0) + 1);
    }

    return Array.from(byTitle.values())
      .map((item) => ({
        ...item,
        count: exactMatchCounts.get(item.title) ?? 0,
      }))
      .sort((a, b) => {
        if (b.count !== a.count) return b.count - a.count;
        return a.title.localeCompare(b.title);
      });
  }, [matches, sportsCatalog, selectedGroup]);

  const statusCounts = useMemo(() => {
    let live = 0;
    let upcoming = 0;
    let finished = 0;
    for (const m of matches) {
      if (selectedGroup !== "Tous" && inferMatchGroup(m) !== selectedGroup) continue;
      if (selectedLeague !== "Toutes" && m.competition !== selectedLeague) continue;
      if (m.match_status === "live") live += 1;
      else if (m.match_status === "finished") finished += 1;
      else upcoming += 1;
    }
    return {
      all: live + upcoming + finished,
      live,
      upcoming,
      finished,
    };
  }, [matches, selectedGroup, selectedLeague]);

  const filteredMatches = useMemo(() => {
    const q = teamQuery.trim().toLowerCase();
    return matches.filter((m) => {
      if (selectedGroup !== "Tous" && inferMatchGroup(m) !== selectedGroup) {
        return false;
      }
      if (selectedLeague !== "Toutes" && m.competition !== selectedLeague) {
        return false;
      }
      if (statusFilter !== "all" && m.match_status !== statusFilter) {
        return false;
      }
      if (!q) return true;
      return (
        m.home_team.toLowerCase().includes(q) ||
        m.away_team.toLowerCase().includes(q) ||
        m.competition.toLowerCase().includes(q) ||
        inferMatchGroup(m).toLowerCase().includes(q)
      );
    });
  }, [matches, selectedGroup, selectedLeague, statusFilter, teamQuery]);

  const selectedLeagueMeta = useMemo(() => {
    if (selectedLeague === "Toutes") return null;
    return leagueOptions.find((l) => l.title === selectedLeague) ?? null;
  }, [selectedLeague, leagueOptions]);

  const displayedMatches = filteredMatches.slice(0, visibleLimit);
  const totalLiveGlobal = matches.filter((m) => m.match_status === "live").length;

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        {t("Chargement...", "Loading...")}
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      {/* Ligne 1 : Titre à gauche + UNIQUEMENT « Tout synchroniser » à l'extrême droite */}
      <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            {t("Matchs & Cotes en direct", "Matches & Live Odds")}
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            {t(
              `Flux officiel The Odds API pour «${session.tenant.name}» : compétitions actives, matchs en direct et cotes 1 / X / 2.`,
              `Official The Odds API feed for "${session.tenant.name}": active competitions, live matches, and 1 / X / 2 odds.`
            )}
          </p>
        </div>

        <button
          type="button"
          disabled={syncingMode !== null}
          onClick={() => {
            const remainingNote =
              quota?.remaining !== null && quota?.remaining !== undefined
                ? t(
                    ` (${quota.remaining} crédits restants ce mois)`,
                    ` (${quota.remaining} credits left this month)`
                  )
                : "";
            const confirmed = window.confirm(
              t(
                `Synchroniser toutes les compétitions actives de The Odds API consomme environ 58 crédits API${remainingNote}. Pour un simple rafraîchissement des matchs en cours, utilisez plutôt «Actualiser le direct & scores» (1 crédit). Continuer ?`,
                `Syncing all active competitions from The Odds API uses ~58 API credits${remainingNote}. To only refresh ongoing matches, use "Refresh live & scores" (1 credit). Continue?`
              )
            );
            if (confirmed) {
              void handleSync("all");
            }
          }}
          className="inline-flex shrink-0 cursor-pointer items-center gap-2 self-start rounded-xl bg-[#B10036] px-4 py-2.5 text-xs sm:text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:opacity-60"
        >
          {syncingMode === "all" ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <RefreshCw className="h-4 w-4" />
          )}
          <span>
            {t(
              "Tout synchroniser (The Odds API)",
              "Sync all (The Odds API)"
            )}
          </span>
        </button>
      </div>

      {/* Ligne 2 : Pastilles d'état + « Actualiser le direct & scores » */}
      <div className="mb-7 flex flex-wrap items-center gap-2.5">
        <span className="inline-flex items-center gap-2 rounded-full border border-[#E5E7EB] bg-white px-3.5 py-2 text-xs font-medium text-[#374151]">
          <span
            className={`h-2 w-2 rounded-full ${
              totalLiveGlobal > 0 ? "animate-pulse bg-[#B10036]" : "bg-emerald-500"
            }`}
          />
          {matches.length} {t("matchs", "matches")} · {totalLiveGlobal}{" "}
          {t("en direct", "live")}
        </span>

        {sportsCatalog.length > 0 && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5E7EB] bg-white px-3.5 py-2 text-xs font-medium text-[#374151]">
            <Globe className="h-3.5 w-3.5 text-[#6B7280]" />
            {sportsCatalog.length} {t("compétitions API", "API competitions")}
          </span>
        )}

        {quota?.remaining !== null && quota?.remaining !== undefined && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-3.5 py-2 text-xs font-semibold text-[#121215]">
            {quota.remaining} {t("crédits API restants", "API credits remaining")}
          </span>
        )}

        <button
          type="button"
          disabled={syncingMode !== null}
          onClick={() => void handleSync("fast")}
          title={t(
            "Actualise les matchs en direct et leurs scores (The Odds API)",
            "Refresh live matches and scores (The Odds API)"
          )}
          className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#D1D5DB] bg-white px-3.5 py-2 text-xs sm:text-sm font-semibold text-[#121215] transition-colors hover:bg-[#F9FAFB] disabled:opacity-60"
        >
          {syncingMode === "fast" ? (
            <Loader2 className="h-4 w-4 animate-spin text-[#B10036]" />
          ) : (
            <Radio className="h-4 w-4 text-[#B10036]" />
          )}
          <span>{t("Actualiser le direct & scores", "Refresh live & scores")}</span>
        </button>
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

      <div className="mb-5 space-y-3">
        {/* Disciplines */}
        <div className="flex flex-wrap items-center gap-2">
          {groupTabs.map((tab) => {
            const active = selectedGroup === tab.label;
            return (
              <button
                key={tab.label}
                type="button"
                onClick={() => {
                  setSelectedGroup(tab.label);
                  setSelectedLeague("Toutes");
                  setVisibleLimit(PAGE_SIZE);
                }}
                className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "bg-[#121215] text-white"
                    : "border border-[#E5E7EB] bg-white text-[#374151] hover:bg-[#F3F4F6]"
                }`}
              >
                <span>{translateSportGroup(tab.label, lang)}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                    active ? "bg-white/15 text-white" : "bg-[#E5E7EB] text-[#374151]"
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Statuts + Recherche + Compétitions */}
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2">
            {(
              [
                { id: "all", label: `${t("Tous", "All")} (${statusCounts.all})` },
                { id: "live", label: `${t("En direct", "Live")} (${statusCounts.live})` },
                { id: "upcoming", label: `${t("À venir", "Upcoming")} (${statusCounts.upcoming})` },
                { id: "finished", label: `${t("Terminés", "Finished")} (${statusCounts.finished})` },
              ] as const
            ).map((st) => {
              const active = statusFilter === st.id;
              return (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => {
                    setStatusFilter(st.id);
                    setVisibleLimit(PAGE_SIZE);
                  }}
                  className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
                    active
                      ? st.id === "live"
                        ? "bg-[#B10036] text-white"
                        : "bg-[#121215] text-white"
                      : "border border-[#E5E7EB] bg-white text-[#374151] hover:bg-[#F9FAFB]"
                  }`}
                >
                  {st.id === "live" && (
                    <span
                      className={`h-2 w-2 rounded-full ${
                        active ? "bg-white animate-pulse" : "bg-[#B10036]"
                      }`}
                    />
                  )}
                  <span>{st.label}</span>
                </button>
              );
            })}
          </div>

          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
            <div className="relative min-w-[230px]">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6B7280]"
              />
              <input
                type="search"
                value={teamQuery}
                onChange={(e) => {
                  setTeamQuery(e.target.value);
                  setVisibleLimit(PAGE_SIZE);
                }}
                placeholder={t(
                  "Rechercher une équipe ou ligue...",
                  "Search a team or league..."
                )}
                aria-label={t(
                  "Rechercher une équipe ou compétition",
                  "Search a team or competition"
                )}
                className="w-full rounded-xl border border-[#D1D5DB] bg-white py-2 pl-9 pr-3.5 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
              />
            </div>

            <select
              aria-label={t(
                "Filtrer par tournoi The Odds API",
                "Filter by The Odds API competition"
              )}
              value={selectedLeague}
              onChange={(e) => {
                setSelectedLeague(e.target.value);
                setVisibleLimit(PAGE_SIZE);
              }}
              className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs sm:text-sm font-medium text-[#121215] focus:border-[#B10036] focus:bg-white focus:outline-none"
            >
              <option value="Toutes">
                {t("Toutes les compétitions", "All competitions")} ({leagueOptions.length})
              </option>
              {leagueOptions.map((lg) => (
                <option key={lg.title} value={lg.title}>
                  {lg.title} ({lg.count})
                </option>
              ))}
            </select>

            {selectedLeagueMeta?.sportKey && (
              <button
                type="button"
                disabled={syncingMode !== null}
                onClick={() =>
                  void handleSync("full", selectedLeagueMeta.sportKey || undefined)
                }
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl border border-[#B10036]/30 bg-[#B10036]/5 px-3 py-2 text-xs font-semibold text-[#B10036] transition-colors hover:bg-[#B10036]/10 disabled:opacity-60"
              >
                {syncingMode === selectedLeagueMeta.sportKey ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Download className="h-3.5 w-3.5" />
                )}
                <span>{t("Charger cette ligue", "Load this league")}</span>
              </button>
            )}
          </div>
        </div>
      </div>

      <MatchesTable
        loading={loading}
        filteredMatches={filteredMatches}
        displayedMatches={displayedMatches}
        visibleLimit={visibleLimit}
        pageSize={PAGE_SIZE}
        nowMs={nowMs}
        syncingMode={syncingMode}
        selectedLeagueMeta={selectedLeagueMeta}
        formatOdd={formatOdd}
        formatKickoff={formatKickoff}
        formatScoreTime={formatScoreTime}
        inferMatchGroup={inferMatchGroup}
        getLiveElapsedMinutes={getLiveElapsedMinutes}
        onSyncLeague={(sportKey) => void handleSync("full", sportKey)}
        onShowMore={() => setVisibleLimit((prev) => prev + PAGE_SIZE)}
      />
    </AppShell>
  );
}
