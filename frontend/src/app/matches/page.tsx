"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Loader2,
  RefreshCw,
  Search,
  Trophy,
} from "lucide-react";

import { AppShell } from "@/components/layout/AppShell";
import { ApiError, fetchMarketSnapshot, refreshSportsFeed } from "@/lib/api";
import { clearSession, readSession, type StoredSession } from "@/lib/session";
import type { MarketMatch } from "@/lib/types";

function formatKickoff(iso: string | null): string {
  if (!iso) return "À confirmer";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("fr-FR", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatOdd(val: number | null): string {
  if (val === null || val === undefined) return "—";
  return Number(val).toFixed(2);
}

export default function MatchesPage() {
  const router = useRouter();
  const [session, setSession] = useState<StoredSession | null>(null);
  const [matches, setMatches] = useState<MarketMatch[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);

  const [selectedLeague, setSelectedLeague] = useState<string>("Tous");
  const [teamQuery, setTeamQuery] = useState<string>("");
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const loadMatches = useCallback(
    async (activeSession: StoredSession) => {
      try {
        const res = await fetchMarketSnapshot(
          activeSession.tenant.slug,
          activeSession.token,
          250
        );
        setSession(activeSession);
        setMatches(res.matches ?? []);
      } catch (err) {
        if (
          err instanceof ApiError &&
          (err.status === 401 || err.status === 403)
        ) {
          clearSession();
          router.replace("/login");
          return;
        }
        setSession(activeSession);
        setFeedback({
          type: "error",
          text:
            err instanceof ApiError
              ? err.message
              : "Impossible de charger les matchs.",
        });
      } finally {
        setLoading(false);
      }
    },
    [router]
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
        const res = await fetchMarketSnapshot(
          activeSession.tenant.slug,
          activeSession.token,
          250
        );
        if (!cancelled) {
          setSession(activeSession);
          setMatches(res.matches ?? []);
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
        if (!cancelled) {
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
    return () => {
      cancelled = true;
    };
  }, [router]);

  async function handleRefreshFeed() {
    if (!session) return;
    setRefreshing(true);
    setFeedback(null);
    try {
      const res = await refreshSportsFeed(
        session.tenant.slug,
        session.token,
        "full"
      );
      await loadMatches(session);
      setFeedback({
        type: "success",
        text: `Matchs actualisés : ${res.stored_counts.matches} affiches disponibles pour ${session.tenant.name}.`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text:
          err instanceof ApiError
            ? err.message
            : "Échec de l'actualisation des matchs.",
      });
    } finally {
      setRefreshing(false);
    }
  }

  const leagues = useMemo(() => {
    const unique = Array.from(
      new Set(matches.map((m) => m.competition).filter(Boolean))
    );
    return ["Tous", ...unique];
  }, [matches]);

  const filteredMatches = useMemo(() => {
    const q = teamQuery.trim().toLowerCase();
    return matches.filter((m) => {
      if (selectedLeague !== "Tous" && m.competition !== selectedLeague) {
        return false;
      }
      if (!q) return true;
      return (
        m.home_team.toLowerCase().includes(q) ||
        m.away_team.toLowerCase().includes(q) ||
        m.competition.toLowerCase().includes(q)
      );
    });
  }, [matches, selectedLeague, teamQuery]);

  if (!session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
        Chargement...
      </main>
    );
  }

  return (
    <AppShell tenant={session.tenant} user={session.user} token={session.token}>
      <div className="mb-7 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="font-serif text-3xl sm:text-[2.2rem] font-semibold tracking-[-0.02em] text-[#121215]">
            Matchs à venir
          </h1>
          <p className="mt-1 text-sm text-[#6B7280]">
            Vrais matchs et cotes officielles sur &laquo;{session.tenant.name}
            &raquo; pour donner envie aux joueurs de revenir.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-2 rounded-full border border-[#E5E7EB] bg-white px-3.5 py-2 text-xs font-medium text-[#374151]">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            {matches.length} matchs actifs
          </span>

          <button
            type="button"
            disabled={refreshing}
            onClick={() => void handleRefreshFeed()}
            className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-4 py-2.5 text-xs sm:text-sm font-semibold text-white shadow-[0_8px_20px_-8px_rgba(177,0,54,0.65)] transition-colors hover:bg-[#8E002B] disabled:opacity-60"
          >
            {refreshing ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <RefreshCw className="h-4 w-4" />
            )}
            <span>Actualiser les matchs</span>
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

      <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
        {/* Filtres équipe & compétition */}
        <div className="flex flex-col gap-3 border-b border-[#E5E7EB] pb-4">
          <div className="relative max-w-md">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6B7280]"
            />
            <input
              type="search"
              value={teamQuery}
              onChange={(e) => setTeamQuery(e.target.value)}
              placeholder="Rechercher une équipe ou compétition..."
              aria-label="Rechercher une équipe ou compétition"
              className="w-full rounded-xl border border-[#D1D5DB] bg-[#F9FAFB] py-2.5 pl-10 pr-4 text-xs sm:text-sm text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap gap-2">
            {leagues.map((league) => {
              const active = selectedLeague === league;
              return (
                <button
                  key={league}
                  type="button"
                  onClick={() => setSelectedLeague(league)}
                  className={`cursor-pointer rounded-xl px-3 py-1.5 text-xs font-medium transition-colors ${
                    active
                      ? "bg-[#121215] text-white"
                      : "border border-[#E5E7EB] bg-[#F9FAFB] text-[#374151] hover:bg-[#F3F4F6]"
                  }`}
                >
                  {league}
                </button>
              );
            })}
          </div>
        </div>

        {loading ? (
          <div className="mt-4 space-y-2.5">
            <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
            <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
            <div className="h-12 animate-pulse rounded-xl bg-[#F3F4F6]" />
          </div>
        ) : filteredMatches.length === 0 ? (
          <div className="py-12 text-center">
            <Trophy className="mx-auto h-8 w-8 text-[#9CA3AF]" />
            <p className="mt-3 text-sm font-medium text-[#121215]">
              Aucun match trouvé
            </p>
            <p className="mt-1 text-xs text-[#6B7280]">
              Cliquez sur &laquo;Actualiser les matchs&raquo; pour charger les
              rencontres à venir.
            </p>
          </div>
        ) : (
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[660px] border-collapse text-left text-xs sm:text-[13px]">
              <thead>
                <tr className="border-b border-[#E5E7EB] text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                  <th className="py-2.5 pr-4">Date &amp; heure</th>
                  <th className="py-2.5 px-3">Compétition</th>
                  <th className="py-2.5 px-3">Affiche</th>
                  <th className="py-2.5 px-3">Cotes 1 / X / 2</th>
                  <th className="py-2.5 pl-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F3F4F6]">
                {filteredMatches.map((match) => {
                  const matchLabel = `${match.home_team} vs ${match.away_team}`;
                  return (
                    <tr
                      key={match.external_match_id}
                      className="hover:bg-[#FCFBFA]"
                    >
                      <td className="py-3.5 pr-4 whitespace-nowrap text-xs font-medium text-[#4B5563]">
                        {formatKickoff(match.kickoff_at_utc)}
                      </td>

                      <td className="py-3.5 px-3 whitespace-nowrap">
                        <span className="rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-1 text-[11px] font-medium text-[#374151]">
                          {match.competition}
                        </span>
                      </td>

                      <td className="py-3.5 px-3 font-semibold text-[#121215]">
                        {matchLabel}
                      </td>

                      <td className="py-3.5 px-3 whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5 text-xs font-semibold tabular-nums text-[#121215]">
                          <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1">
                            {formatOdd(match.odds?.["1"])}
                          </span>
                          <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1 text-[#6B7280]">
                            {formatOdd(match.odds?.X)}
                          </span>
                          <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1">
                            {formatOdd(match.odds?.["2"])}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 pl-3 text-right whitespace-nowrap">
                        <Link
                          href={`/campaigns?match=${encodeURIComponent(matchLabel)}`}
                          className="inline-flex items-center gap-1 text-xs font-semibold text-[#B10036] hover:underline"
                        >
                          <span>Utiliser pour un SMS</span>
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </AppShell>
  );
}
