"use client";

/**
 * Tableau des matchs, scores en direct/terminés et cotes 1 / X / 2 sur `/matches`.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/matches/page.tsx`.
 * - Ce qu'il affiche : statut en direct (avec minutes écoulées), score live/final,
 *   compétition, cotes officielles The Odds API et lien direct pour préparer un SMS.
 */

import Link from "next/link";
import { ArrowRight, Download, Trophy } from "lucide-react";

import { translateSportGroup, useLanguage } from "@/lib/i18n";
import type { MarketMatch } from "@/lib/types";

interface SelectedLeagueMeta {
  title: string;
  sportKey: string | null;
}

interface MatchesTableProps {
  loading: boolean;
  filteredMatches: MarketMatch[];
  displayedMatches: MarketMatch[];
  visibleLimit: number;
  pageSize: number;
  nowMs: number | null;
  syncingMode: string | null;
  selectedLeagueMeta: SelectedLeagueMeta | null;
  formatOdd: (val: number | null) => string;
  formatKickoff: (iso: string | null) => string;
  formatScoreTime: (iso: string | null) => string | null;
  inferMatchGroup: (match: MarketMatch) => string;
  getLiveElapsedMinutes: (match: MarketMatch, nowMs: number | null) => number | null;
  onSyncLeague: (sportKey: string) => void;
  onShowMore: () => void;
}

export function MatchesTable({
  loading,
  filteredMatches,
  displayedMatches,
  visibleLimit,
  pageSize,
  nowMs,
  syncingMode,
  selectedLeagueMeta,
  formatOdd,
  formatKickoff,
  formatScoreTime,
  inferMatchGroup,
  getLiveElapsedMinutes,
  onSyncLeague,
  onShowMore,
}: MatchesTableProps) {
  const { lang, t } = useLanguage();

  return (
    <section className="rounded-2xl border border-[#E5E7EB] bg-white p-5 sm:p-6 shadow-[0_1px_3px_rgba(18,18,21,0.04)]">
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
            {t("Aucun match trouvé pour ce filtre", "No matches found for this filter")}
          </p>
          <p className="mt-1 text-xs text-[#6B7280]">
            {selectedLeagueMeta?.sportKey
              ? t(
                  `Cette compétition (${selectedLeagueMeta.title}) est active sur The Odds API mais n'a pas encore été chargée ou ne compte aucun match ouvert en ce moment.`,
                  `This competition (${selectedLeagueMeta.title}) is active on The Odds API but hasn't been loaded yet or currently has no open markets.`
                )
              : t(
                  "Cliquez sur «Actualiser le direct & scores» ou «Tout synchroniser» pour récupérer tous les matchs.",
                  'Click "Refresh live & scores" or "Sync all" to fetch matches.'
                )}
          </p>
          {selectedLeagueMeta?.sportKey && (
            <button
              type="button"
              disabled={syncingMode !== null}
              onClick={() => onSyncLeague(selectedLeagueMeta.sportKey!)}
              className="mt-4 inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#B10036] px-4 py-2 text-xs font-semibold text-white hover:bg-[#8E002B]"
            >
              <Download className="h-3.5 w-3.5" />
              <span>
                {t("Interroger", "Fetch")} {selectedLeagueMeta.title}
              </span>
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[700px] border-collapse text-left text-xs sm:text-[13px]">
              <thead>
                <tr className="border-b border-[#E5E7EB] text-[11px] font-semibold uppercase tracking-wide text-[#6B7280]">
                  <th className="py-2.5 pr-4">{t("Statut / Heure", "Status / Kickoff")}</th>
                  <th className="py-2.5 px-3">{t("Discipline & Compétition", "Sport & Competition")}</th>
                  <th className="py-2.5 px-3">{t("Affiche", "Fixture")}</th>
                  <th className="py-2.5 px-3">{t("Cotes 1 / X / 2", "1 / X / 2 Odds")}</th>
                  <th className="py-2.5 pl-3 text-right">{t("Action", "Action")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#F3F4F6]">
                {displayedMatches.map((match) => {
                  const matchLabel = `${match.home_team} vs ${match.away_team}`;
                  const groupLabel = translateSportGroup(inferMatchGroup(match), lang);
                  const bestBk =
                    typeof match.pre_match_stats?.best_bookmaker === "string"
                      ? match.pre_match_stats.best_bookmaker
                      : null;
                  const bkCount =
                    typeof match.pre_match_stats?.bookmakers_count === "number"
                      ? match.pre_match_stats.bookmakers_count
                      : null;
                  const elapsedMin = getLiveElapsedMinutes(match, nowMs);
                  const hasScore =
                    match.live_score &&
                    match.live_score.home !== null &&
                    match.live_score.away !== null;
                  const scoreUpdatedAt = match.live_score?.last_update
                    ? formatScoreTime(match.live_score.last_update)
                    : null;

                  return (
                    <tr key={match.external_match_id} className="hover:bg-[#FCFBFA]">
                      <td className="py-3.5 pr-4 whitespace-nowrap text-xs">
                        <div className="flex flex-col items-start gap-1">
                          {match.match_status === "live" ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="inline-flex items-center gap-1.5 rounded-full bg-[#B10036] px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white">
                                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-white" />
                                {t("En direct", "Live")}
                              </span>
                              {elapsedMin !== null && (
                                <span
                                  title={t(
                                    "Temps estimé écoulé depuis le coup d'envoi",
                                    "Estimated minutes elapsed since kickoff"
                                  )}
                                  className="inline-flex rounded-full border border-[#B10036]/25 bg-[#B10036]/10 px-2 py-0.5 text-[10px] font-bold text-[#B10036]"
                                >
                                  ~{elapsedMin} min
                                </span>
                              )}
                            </div>
                          ) : match.match_status === "finished" ? (
                            <span className="inline-flex rounded-full bg-[#F3F4F6] px-2 py-0.5 text-[10px] font-semibold text-[#6B7280]">
                              {t("Terminé", "Finished")}
                            </span>
                          ) : null}
                          <span className="font-medium text-[#4B5563]">
                            {formatKickoff(match.kickoff_at_utc)}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 px-3 whitespace-nowrap">
                        <div className="flex flex-col items-start gap-1">
                          <span className="text-[10px] font-semibold uppercase tracking-wide text-[#6B7280]">
                            {groupLabel}
                          </span>
                          <span className="rounded-full border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-0.5 text-[11px] font-medium text-[#374151]">
                            {match.competition}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 px-3">
                        <div className="flex flex-wrap items-center gap-2 font-semibold text-[#121215]">
                          <span>{matchLabel}</span>
                          {hasScore && (
                            <span
                              className={`inline-flex items-center rounded-lg px-2 py-0.5 text-xs font-bold tabular-nums ${
                                match.match_status === "live"
                                  ? "bg-[#B10036] text-white"
                                  : "border border-[#E5E7EB] bg-[#F3F4F6] text-[#121215]"
                              }`}
                            >
                              {match.live_score?.home} - {match.live_score?.away}
                            </span>
                          )}
                        </div>
                        {(bestBk || bkCount !== null || scoreUpdatedAt) && (
                          <div className="mt-0.5 text-[11px] text-[#6B7280]">
                            {bestBk
                              ? `${t("Bookmaker :", "Bookmaker:")} ${bestBk}`
                              : t("Cotes officielles", "Official odds")}
                            {bkCount !== null && bkCount > 0
                              ? ` · ${bkCount} bookmaker${bkCount > 1 ? "s" : ""}`
                              : ""}
                            {scoreUpdatedAt
                              ? ` · ${t("Score maj", "Score updated")} ${scoreUpdatedAt}`
                              : ""}
                          </div>
                        )}
                      </td>

                      <td className="py-3.5 px-3 whitespace-nowrap">
                        <div className="inline-flex items-center gap-1.5 text-xs font-semibold tabular-nums text-[#121215]">
                          <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1">
                            {formatOdd(match.odds?.["1"])}
                          </span>
                          {match.odds?.X !== null && match.odds?.X !== undefined ? (
                            <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1 text-[#6B7280]">
                              {formatOdd(match.odds?.X)}
                            </span>
                          ) : (
                            <span className="rounded-lg border border-transparent px-1.5 py-1 text-[#D1D5DB]">
                              —
                            </span>
                          )}
                          <span className="rounded-lg border border-[#E5E7EB] bg-white px-2.5 py-1">
                            {formatOdd(match.odds?.["2"])}
                          </span>
                        </div>
                      </td>

                      <td className="py-3.5 pl-3 text-right whitespace-nowrap">
                        <Link
                          href={`/campaigns?mode=new&matchId=${encodeURIComponent(
                            match.external_match_id
                          )}&match=${encodeURIComponent(matchLabel)}`}
                          className="inline-flex items-center gap-1 text-xs font-semibold text-[#B10036] hover:underline"
                        >
                          <span>{t("Utiliser pour un SMS", "Use for SMS")}</span>
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Link>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {filteredMatches.length > visibleLimit && (
            <div className="mt-5 flex items-center justify-between border-t border-[#E5E7EB] pt-4 text-xs text-[#6B7280]">
              <span>
                {t("Affichage de", "Showing")} {displayedMatches.length}{" "}
                {t("sur", "of")} {filteredMatches.length}{" "}
                {t("matchs trouvés", "matches found")}
              </span>
              <button
                type="button"
                onClick={onShowMore}
                className="cursor-pointer rounded-xl border border-[#D1D5DB] bg-white px-4 py-2 text-xs font-semibold text-[#121215] hover:bg-[#F9FAFB]"
              >
                {t("Afficher", "Show")}{" "}
                {Math.min(pageSize, filteredMatches.length - visibleLimit)}{" "}
                {t("matchs suivants", "more matches")}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
