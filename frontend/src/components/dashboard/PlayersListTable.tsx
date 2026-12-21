"use client";

import {
  Ban,
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  Search,
  X,
} from "lucide-react";

import {
  translatePersona,
  translateReason,
  translateRiskLevel,
  useLanguage,
} from "@/lib/i18n";
import type { ChurnTarget, PersonaSummary } from "@/lib/types";
import type { ListCategory } from "./DashboardKpiCards";

interface PlayersListTableProps {
  category: ListCategory;
  personas: PersonaSummary[];
  selectedPersona: string;
  searchInput: string;
  activeSearch: string;
  tabCounts: {
    regular: number;
    moderate: number;
    urgent: number;
    neverContact: number;
  };
  targets: ChurnTarget[];
  totalMatching: number;
  pageOffset: number;
  pageSize: number;
  targetsLoading: boolean;
  downloadingCsv: boolean;
  formatCount: (value: number) => string;
  onSearchInputChange: (val: string) => void;
  onSearchSubmit: (e: React.FormEvent<HTMLFormElement>) => void;
  onClearSearch: () => void;
  onChangePersona: (persona: string) => void;
  onChangeCategory: (cat: ListCategory) => void;
  onResetFilters: () => void;
  onExportCsv: () => void;
  onPaginate: (nextOffset: number) => void;
}

/**
 * Tableau interactif des joueurs sur la page `/dashboard`.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/dashboard/page.tsx`.
 * - Fonctions clés : recherche par ID/motif, filtre par profil joueur (qui met à jour
 *   les 4 compteurs d'onglets), export CSV exact de la liste filtrée et pagination.
 * - En cas de tableau vide, vérifier les filtres actifs ou relancer « Recalculer les risques ».
 */
export function PlayersListTable({
  category,
  personas,
  selectedPersona,
  searchInput,
  activeSearch,
  tabCounts,
  targets,
  totalMatching,
  pageOffset,
  pageSize,
  targetsLoading,
  downloadingCsv,
  formatCount,
  onSearchInputChange,
  onSearchSubmit,
  onClearSearch,
  onChangePersona,
  onChangeCategory,
  onResetFilters,
  onExportCsv,
  onPaginate,
}: PlayersListTableProps) {
  const { lang, t } = useLanguage();

  const startIndex = totalMatching === 0 ? 0 : pageOffset + 1;
  const endIndex = Math.min(pageOffset + targets.length, totalMatching);
  const canPrev = pageOffset > 0;
  const canNext = pageOffset + targets.length < totalMatching;

  return (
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
            <form onSubmit={onSearchSubmit} className="relative flex items-center">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 h-3.5 w-3.5 text-[#6B7280]"
              />
              <input
                type="text"
                value={searchInput}
                onChange={(e) => onSearchInputChange(e.target.value)}
                placeholder={t("Chercher un ID ou motif...", "Search ID or reason...")}
                aria-label={t("Chercher un ID joueur ou motif", "Search player ID or reason")}
                className="w-52 sm:w-60 rounded-xl border border-[#D1D5DB] bg-[#F9FAFB] py-2 pl-8 pr-8 text-xs text-[#121215] placeholder:text-[#9CA3AF] focus:border-[#B10036] focus:bg-white focus:outline-none"
              />
              {searchInput && (
                <button
                  type="button"
                  onClick={onClearSearch}
                  aria-label={t("Effacer la recherche", "Clear search")}
                  className="absolute right-2 rounded p-0.5 text-[#6B7280] hover:text-[#121215]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </form>

            <select
              aria-label={t("Filtrer par groupe de joueurs", "Filter by player profile")}
              value={selectedPersona}
              onChange={(e) => onChangePersona(e.target.value)}
              className="rounded-xl border border-[#D1D5DB] bg-white px-3 py-2 text-xs font-medium text-[#121215] focus:border-[#B10036] focus:outline-none"
            >
              <option value="">{t("Tous les profils", "All profiles")}</option>
              {personas.map((p) => (
                <option key={p.persona} value={p.persona}>
                  {translatePersona(p.persona, lang)}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={downloadingCsv || totalMatching === 0}
              onClick={onExportCsv}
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
              onClick={onResetFilters}
              className="font-semibold text-[#B10036] hover:underline"
            >
              {t("Réinitialiser", "Reset")}
            </button>
          </div>
        )}

        {/* 4 onglets mutuellement exclusifs */}
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onChangeCategory("regular")}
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
            onClick={() => onChangeCategory("moderate")}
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
            onClick={() => onChangeCategory("urgent")}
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
            onClick={() => onChangeCategory("never_contact")}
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
                <th className="py-2.5 pr-4">{t("Joueur & profil", "Player & profile")}</th>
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
                  <tr key={player.player_ref} className="hover:bg-[#FCFBFA]">
                    <td className="py-3 pr-4">
                      <p className="font-semibold text-[#121215]">{player.player_ref}</p>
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
                          {translateRiskLevel(player.risk_level, lang)} · {pctFormatted}
                        </span>
                      )}
                    </td>

                    <td className="py-3 px-3 whitespace-nowrap text-xs text-[#374151]">
                      {category === "never_contact" ? (
                        <span className="font-medium tabular-nums">
                          {translateRiskLevel(player.risk_level, lang)} ({pctFormatted})
                        </span>
                      ) : (
                        <>
                          <p className="font-medium tabular-nums">
                            {Math.round(player.days_since_last_activity)}{" "}
                            {t("j sans pari", "d without bet")}
                          </p>
                          {category === "urgent" && (
                            <p className="text-[11px] text-[#6B7280]">
                              {player.payment_failures} {t("échec(s)", "failure(s)")} ·{" "}
                              {player.payment_method}
                            </p>
                          )}
                          {category === "regular" && (
                            <p className="text-[11px] text-[#6B7280] tabular-nums">
                              ${player.avg_bet_usd.toFixed(0)} {t("mise moy.", "avg bet")}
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
                            : t("Activité régulière et stable", "Steady, regular activity")}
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
            <strong className="text-[#121215]">{formatCount(totalMatching)}</strong>
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={!canPrev || targetsLoading}
              onClick={() => onPaginate(Math.max(0, pageOffset - pageSize))}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
              {t("Précédent", "Previous")}
            </button>
            <button
              type="button"
              disabled={!canNext || targetsLoading}
              onClick={() => onPaginate(pageOffset + pageSize)}
              className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#D1D5DB] bg-white px-3 py-1.5 font-medium text-[#121215] hover:bg-[#F9FAFB] disabled:cursor-not-allowed disabled:opacity-45"
            >
              {t("Suivant", "Next")}
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
