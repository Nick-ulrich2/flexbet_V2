"use client";

import {
  Languages,
  Loader2,
  Radio,
  RefreshCw,
  Search,
  Sparkles,
  Zap,
} from "lucide-react";

import { useLanguage } from "@/lib/i18n";
import type { MarketMatch } from "@/lib/types";

export type MatchMode = "auto" | "live" | "pick";

export interface LiveIdea {
  id: string;
  titleFr: string;
  titleEn: string;
  descFr: string;
  descEn: string;
  leverFr: string;
  leverEn: string;
  promoFr: string;
  promoEn: string;
}

/**
 * Formulaire guidé en 3 étapes affiché dans l'onglet « Nouvelle campagne » de `/campaigns`.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui gère l'envoi API : `frontend/src/app/campaigns/page.tsx`.
 * - Route appelée à la soumission : `POST /api/v1/workspace/{slug}/campaigns/generate`.
 * - Les 3 étapes : (1) public et niveau d'urgence, (2) choix du match ou du Direct
 *   The Odds API avec idées prêtes à cliquer, (3) langue de rédaction FR/EN et offre.
 */
// Idées prêtes à cliquer pour exploiter les matchs en direct sans repartir de zéro.
export const LIVE_MARKETING_IDEAS: LiveIdea[] = [
  {
    id: "live-flash",
    titleFr: "Pari Flash Live (cotes en direct)",
    titleEn: "Live Flash Bet (in-play odds)",
    descFr: "Captez l'émotion du direct avec une mise rapide avant la fin de la mi-temps.",
    descEn: "Capture live excitement with a fast stake before half-time.",
    leverFr: "Pari Flash Live sur les cotes en direct (+10 % gains ou mise offerte)",
    leverEn: "In-play Live Flash bet on live odds (+10% winnings or free stake)",
    promoFr: "Bonus Live 100% jusqu'à 5 $ sur le match en cours",
    promoEn: "100% Live Bonus up to $5 on the ongoing match",
  },
  {
    id: "live-urgency",
    titleFr: "Urgence fin de match (2e mi-temps)",
    titleEn: "End-of-match urgency (2nd half)",
    descFr: "Jouez sur le suspense des dernières minutes pour réactiver les joueurs hésitants.",
    descEn: "Leverage final-minute suspense to reactivate hesitant players.",
    leverFr: "Action urgence 2e mi-temps : score serré à saisir maintenant",
    leverEn: "2nd half urgency play: tight score to bet on right now",
    promoFr: "Cashback Live 25 % si le pari fin de match perd",
    promoEn: "25% Live Cashback if your late-match bet loses",
  },
  {
    id: "live-vip",
    titleFr: "Cash-Out & Bonus dépôt instantané",
    titleEn: "Cash-Out & Instant Deposit Bonus",
    descFr: "Rassurez les joueurs sensibles aux paiements avec un dépôt mobile fluide.",
    descEn: "Reassure payment-sensitive players with frictionless mobile deposit.",
    leverFr: "Dépôt Mobile Money instantané + suivi Cash-Out en direct",
    leverEn: "Instant Mobile Money deposit + live Cash-Out control",
    promoFr: "Frais dépôt offerts + ticket Live sécurisé",
    promoEn: "Zero deposit fees + protected Live bet ticket",
  },
];

// Estime le nombre de minutes écoulées pour un match en direct à partir de son coup d'envoi.
function getLiveElapsed(match: MarketMatch, nowMs: number | null): number | null {
  if (match.match_status !== "live") return null;
  if (nowMs !== null && match.kickoff_at_utc) {
    const kickoff = Date.parse(match.kickoff_at_utc);
    if (!Number.isNaN(kickoff) && kickoff <= nowMs) {
      return Math.max(1, Math.floor((nowMs - kickoff) / 60000));
    }
  }
  return typeof match.elapsed_minutes_est === "number" ? match.elapsed_minutes_est : null;
}

interface PersonaOption {
  value: string;
  label: string;
}

interface NewCampaignFormProps {
  targetPersona: string;
  riskScope: "at_risk" | "Critique" | "Modéré";
  personaOptions: PersonaOption[];
  matchMode: MatchMode;
  featuredMatchId: string;
  matchQuery: string;
  filteredMatches: MarketMatch[];
  liveMatches: MarketMatch[];
  totalMatchesCount: number;
  matchesLoading: boolean;
  selectedMatchObj: MarketMatch | null;
  refreshingLive: boolean;
  nowMs: number | null;
  campaignLang: "fr" | "en";
  selectedLiveIdeaId: string;
  lever: string;
  promoNote: string;
  generating: boolean;
  formatDateTime: (iso: string | null | undefined) => string;
  onChangeTargetPersona: (value: string) => void;
  onChangeRiskScope: (scope: "at_risk" | "Critique" | "Modéré") => void;
  onChangeMatchMode: (mode: MatchMode) => void;
  onChangeFeaturedMatchId: (id: string) => void;
  onChangeMatchQuery: (value: string) => void;
  onRefreshLive: () => void;
  onApplyLiveIdea: (idea: LiveIdea) => void;
  onSwitchCampaignLang: (nextLang: "fr" | "en") => void;
  onChangeLever: (value: string) => void;
  onChangePromoNote: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
}

// Formulaire guidé en 3 étapes pour lancer la génération IA d'une campagne (SMS + PDF + Excel).
export function NewCampaignForm({
  targetPersona,
  riskScope,
  personaOptions,
  matchMode,
  featuredMatchId,
  matchQuery,
  filteredMatches,
  liveMatches,
  totalMatchesCount,
  matchesLoading,
  selectedMatchObj,
  refreshingLive,
  nowMs,
  campaignLang,
  selectedLiveIdeaId,
  lever,
  promoNote,
  generating,
  formatDateTime,
  onChangeTargetPersona,
  onChangeRiskScope,
  onChangeMatchMode,
  onChangeFeaturedMatchId,
  onChangeMatchQuery,
  onRefreshLive,
  onApplyLiveIdea,
  onSwitchCampaignLang,
  onChangeLever,
  onChangePromoNote,
  onSubmit,
}: NewCampaignFormProps) {
  const { isEn, t } = useLanguage();

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-2xl border border-slate-200 bg-white p-5 sm:p-7 shadow-sm space-y-6"
    >
      {/* ÉTAPE 1 : PUBLIC & NIVEAU DE RISQUE */}
      <div className="space-y-3">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
            1
          </span>
          <h2 className="text-sm font-bold text-slate-900">
            {t(
              "Choisir le public et le niveau de risque",
              "Choose audience & churn risk scope"
            )}
          </h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="persona-select"
              className="block text-xs font-semibold text-slate-700 mb-1.5"
            >
              {t("Catégorie de joueurs", "Player segment")}
            </label>
            <select
              id="persona-select"
              value={targetPersona}
              onChange={(e) => onChangeTargetPersona(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
            >
              {personaOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <span className="block text-xs font-semibold text-slate-700 mb-1.5">
              {t("Urgence de départ", "Churn urgency")}
            </span>
            <div className="grid grid-cols-3 gap-2">
              {[
                {
                  value: "at_risk" as const,
                  label: t("Tous à risque", "All at-risk"),
                },
                {
                  value: "Critique" as const,
                  label: t("Départs urgents", "Urgent churn"),
                },
                {
                  value: "Modéré" as const,
                  label: t("À surveiller", "To watch"),
                },
              ].map((scope) => (
                <button
                  key={scope.value}
                  type="button"
                  onClick={() => onChangeRiskScope(scope.value)}
                  className={`rounded-xl border px-2.5 py-2.5 text-xs font-semibold transition-all ${
                    riskScope === scope.value
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  {scope.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>

      <hr className="border-slate-200" />

      {/* ÉTAPE 2 : MATCH & MODE EN DIRECT */}
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-2">
            <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
              2
            </span>
            <h2 className="text-sm font-bold text-slate-900">
              {t(
                "Mettre en avant un match ou le Direct (The ODDS API)",
                "Highlight a match or Live event (The ODDS API)"
              )}
            </h2>
          </div>
          <span className="text-xs font-medium text-slate-500">
            {matchesLoading ? (
              <span className="inline-flex items-center gap-1">
                <Loader2 className="h-3 w-3 animate-spin" />
                {t("Chargement des matchs...", "Loading matches...")}
              </span>
            ) : (
              <>
                {totalMatchesCount}{" "}
                {t("matchs synchronisés ·", "synced matches ·")}{" "}
                <strong className="text-[#DC2626]">
                  {liveMatches.length} {t("en direct", "live")}
                </strong>
              </>
            )}
          </span>
        </div>

        {/* 3 boutons de mode */}
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <button
            type="button"
            onClick={() => {
              onChangeMatchMode("auto");
              onChangeFeaturedMatchId("");
            }}
            className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
              matchMode === "auto"
                ? "border-slate-900 bg-slate-900 text-white"
                : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-50"
            }`}
          >
            <div className="flex items-center gap-2 text-xs font-bold">
              <Sparkles className="h-3.5 w-3.5" />
              {t("Choix automatique (IA)", "Automatic choice (AI)")}
            </div>
            <p
              className={`text-[11px] mt-1 ${
                matchMode === "auto" ? "text-slate-300" : "text-slate-500"
              }`}
            >
              {t(
                "L'IA sélectionne les meilleures affiches du jour.",
                "AI picks top matches from the live feed."
              )}
            </p>
          </button>

          <button
            type="button"
            onClick={() => onChangeMatchMode("live")}
            className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
              matchMode === "live"
                ? "border-[#DC2626] bg-[#DC2626] text-white"
                : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-rose-50/60"
            }`}
          >
            <div className="flex items-center gap-2 text-xs font-bold">
              <Radio className="h-3.5 w-3.5 animate-pulse" />
              {t(
                `Matchs EN DIRECT (${liveMatches.length})`,
                `LIVE Matches (${liveMatches.length})`
              )}
            </div>
            <p
              className={`text-[11px] mt-1 ${
                matchMode === "live" ? "text-rose-100" : "text-slate-500"
              }`}
            >
              {t(
                "Mettre en avant le direct + idées flash à exploiter.",
                "Highlight in-play action + flash ideas."
              )}
            </p>
          </button>

          <button
            type="button"
            onClick={() => onChangeMatchMode("pick")}
            className={`rounded-xl border px-3.5 py-3 text-left transition-all ${
              matchMode === "pick"
                ? "border-slate-900 bg-slate-900 text-white"
                : "border-slate-300 bg-[#FCFBFA] text-slate-700 hover:bg-slate-50"
            }`}
          >
            <div className="flex items-center gap-2 text-xs font-bold">
              <Search className="h-3.5 w-3.5" />
              {t(
                `Choisir un match (${totalMatchesCount} dispo)`,
                `Pick a match (${totalMatchesCount} avail.)`
              )}
            </div>
            <p
              className={`text-[11px] mt-1 ${
                matchMode === "pick" ? "text-slate-300" : "text-slate-500"
              }`}
            >
              {t(
                "Rechercher parmi tous les matchs synchronisés.",
                "Search across every synced match."
              )}
            </p>
          </button>
        </div>

        {/* PANNEAU MODE EN DIRECT */}
        {matchMode === "live" && (
          <div className="rounded-2xl border border-rose-200 bg-rose-50/40 p-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="inline-flex h-2.5 w-2.5 rounded-full bg-[#DC2626] animate-pulse" />
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-900">
                  {t(
                    "Matchs actuellement en direct",
                    "Matches currently LIVE"
                  )}
                </h3>
              </div>
              <button
                type="button"
                onClick={onRefreshLive}
                disabled={refreshingLive}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 ${
                    refreshingLive ? "animate-spin" : ""
                  }`}
                />
                {t("Vérifier le direct", "Refresh Live")}
              </button>
            </div>

            {liveMatches.length === 0 ? (
              <div className="rounded-xl border border-dashed border-rose-300 bg-white p-4 text-xs text-slate-600 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <span>
                  {t(
                    "Aucun match en direct détecté à cette minute. Actualisez le direct ou choisissez parmi tous les matchs à venir.",
                    "No live matches detected right now. Refresh the live feed or pick from upcoming matches."
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => onChangeMatchMode("pick")}
                  className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white shrink-0"
                >
                  {t(
                    `Voir les ${totalMatchesCount} matchs`,
                    `Browse ${totalMatchesCount} matches`
                  )}
                </button>
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-60 overflow-y-auto pr-1">
                {liveMatches.map((m) => {
                  const isPicked = featuredMatchId === m.external_match_id;
                  const elapsed = getLiveElapsed(m, nowMs);
                  return (
                    <button
                      key={m.external_match_id}
                      type="button"
                      onClick={() =>
                        onChangeFeaturedMatchId(
                          isPicked ? "" : m.external_match_id
                        )
                      }
                      className={`rounded-xl border p-3 text-left transition-all ${
                        isPicked
                          ? "border-[#DC2626] bg-white ring-2 ring-[#DC2626]/20"
                          : "border-slate-200 bg-white hover:border-slate-300"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 text-[11px]">
                        <span className="font-semibold text-slate-500 truncate">
                          {m.competition}
                        </span>
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 font-bold text-[#DC2626] shrink-0">
                          ● LIVE {elapsed ? `~${elapsed}'` : ""}
                        </span>
                      </div>
                      <p className="text-xs font-bold text-slate-900 mt-1">
                        {m.home_team} vs {m.away_team}
                      </p>
                      <div className="flex items-center justify-between mt-1.5 text-[11px] text-slate-600">
                        <span>
                          {m.odds["1"] ?? "—"} / {m.odds.X ?? "—"} /{" "}
                          {m.odds["2"] ?? "—"}
                        </span>
                        {m.live_score &&
                          m.live_score.home !== null &&
                          m.live_score.away !== null && (
                            <span className="rounded bg-slate-900 px-1.5 py-0.5 font-bold text-white">
                              {m.live_score.home} - {m.live_score.away}
                            </span>
                          )}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            {/* Idées marketing à exploiter avec le Direct */}
            <div className="space-y-2 pt-1">
              <div className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
                <Zap className="h-3.5 w-3.5 text-[#DC2626]" />
                {t(
                  "Idées prêtes à cliquer pour exploiter le Direct :",
                  "One-click ideas to exploit Live matches:"
                )}
              </div>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {LIVE_MARKETING_IDEAS.map((idea) => {
                  const activeIdea = selectedLiveIdeaId === idea.id;
                  return (
                    <button
                      key={idea.id}
                      type="button"
                      onClick={() => onApplyLiveIdea(idea)}
                      className={`rounded-xl border p-3 text-left transition-all ${
                        activeIdea
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-200 bg-white text-slate-800 hover:border-slate-400"
                      }`}
                    >
                      <p className="text-xs font-bold">
                        {campaignLang === "en" || isEn
                          ? idea.titleEn
                          : idea.titleFr}
                      </p>
                      <p
                        className={`text-[11px] mt-1 leading-snug ${
                          activeIdea ? "text-slate-300" : "text-slate-500"
                        }`}
                      >
                        {campaignLang === "en" || isEn
                          ? idea.descEn
                          : idea.descFr}
                      </p>
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {/* PANNEAU RECHERCHE TOUS LES MATCHS */}
        {matchMode === "pick" && (
          <div className="rounded-2xl border border-slate-200 bg-[#FCFBFA] p-4 space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
              <div className="relative flex-1">
                <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={matchQuery}
                  onChange={(e) => onChangeMatchQuery(e.target.value)}
                  placeholder={t(
                    `Rechercher équipe ou ligue parmi ${totalMatchesCount} matchs...`,
                    `Search team or league across ${totalMatchesCount} matches...`
                  )}
                  className="w-full rounded-xl border border-slate-300 bg-white pl-9 pr-3 py-2 text-xs text-slate-900 focus:border-slate-900 focus:outline-none"
                />
              </div>
              <span className="text-[11px] text-slate-500 shrink-0">
                {filteredMatches.length} / {totalMatchesCount}{" "}
                {t("matchs", "matches")}
              </span>
            </div>

            {selectedMatchObj && (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 flex items-center justify-between gap-2">
                <span>
                  <strong>{t("Sélectionné :", "Selected:")}</strong>{" "}
                  {selectedMatchObj.home_team} vs{" "}
                  {selectedMatchObj.away_team} ({selectedMatchObj.competition})
                </span>
                <button
                  type="button"
                  onClick={() => onChangeFeaturedMatchId("")}
                  className="font-semibold underline"
                >
                  {t("Retirer", "Clear")}
                </button>
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 gap-2 max-h-64 overflow-y-auto pr-1">
              {filteredMatches.slice(0, 80).map((m) => {
                const isPicked = featuredMatchId === m.external_match_id;
                return (
                  <button
                    key={m.external_match_id}
                    type="button"
                    onClick={() =>
                      onChangeFeaturedMatchId(
                        isPicked ? "" : m.external_match_id
                      )
                    }
                    className={`rounded-xl border p-2.5 text-left transition-all ${
                      isPicked
                        ? "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-white text-slate-800 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px]">
                      <span
                        className={`truncate ${
                          isPicked ? "text-slate-300" : "text-slate-500"
                        }`}
                      >
                        {m.competition}
                      </span>
                      {m.match_status === "live" ? (
                        <span className="rounded-full bg-[#DC2626] px-1.5 py-0.5 text-[10px] font-bold text-white">
                          LIVE
                        </span>
                      ) : (
                        <span
                          className={`shrink-0 ${
                            isPicked ? "text-slate-300" : "text-slate-400"
                          }`}
                        >
                          {formatDateTime(m.kickoff_at_utc)}
                        </span>
                      )}
                    </div>
                    <p className="text-xs font-bold mt-0.5 truncate">
                      {m.home_team} vs {m.away_team}
                    </p>
                    <p
                      className={`text-[11px] mt-0.5 ${
                        isPicked ? "text-slate-300" : "text-slate-500"
                      }`}
                    >
                      1: {m.odds["1"] ?? "—"} · X: {m.odds.X ?? "—"} · 2:{" "}
                      {m.odds["2"] ?? "—"}
                    </p>
                  </button>
                );
              })}
            </div>
            {filteredMatches.length > 80 && (
              <p className="text-[11px] text-slate-500">
                {t(
                  "Affichage limité aux 80 premiers résultats — précisez votre recherche ci-dessus.",
                  "Showing first 80 matches — narrow your search above."
                )}
              </p>
            )}
          </div>
        )}
      </div>

      <hr className="border-slate-200" />

      {/* ÉTAPE 3 : LANGUE DE LA CAMPAGNE + OFFRE MARKETING */}
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded-full bg-slate-900 text-xs font-bold text-white">
            3
          </span>
          <h2 className="text-sm font-bold text-slate-900">
            {t(
              "Choisir la langue de la campagne et l'offre",
              "Choose campaign language & marketing offer"
            )}
          </h2>
        </div>

        {/* Sélecteur dédié langue de génération de la campagne */}
        <div className="rounded-xl border border-slate-200 bg-[#FCFBFA] p-3.5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Languages className="h-4 w-4 text-[#DC2626] shrink-0" />
            <div>
              <p className="text-xs font-bold text-slate-900">
                {t(
                  "Langue de rédaction (IA, SMS & PDF)",
                  "Output language (AI, SMS & PDF)"
                )}
              </p>
              <p className="text-[11px] text-slate-500">
                {t(
                  "Indépendant de la langue du menu : choisissez dans quelle langue les joueurs recevront le SMS.",
                  "Independent from UI language: pick which language the SMS and PDF brief will use."
                )}
              </p>
            </div>
          </div>

          <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 self-start sm:self-auto">
            <button
              type="button"
              onClick={() => onSwitchCampaignLang("fr")}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-all ${
                campaignLang === "fr"
                  ? "bg-slate-900 text-white"
                  : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              🇫🇷 Français
            </button>
            <button
              type="button"
              onClick={() => onSwitchCampaignLang("en")}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold transition-all ${
                campaignLang === "en"
                  ? "bg-slate-900 text-white"
                  : "text-slate-700 hover:bg-slate-100"
              }`}
            >
              🇬🇧 English
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="lever-input"
              className="block text-xs font-semibold text-slate-700 mb-1.5"
            >
              {t("Idée principale / Levier", "Main offer / Lever")}
            </label>
            <input
              id="lever-input"
              type="text"
              value={lever}
              onChange={(e) => onChangeLever(e.target.value)}
              placeholder={t(
                "Ex : Freebet 2$ sur match phare",
                "e.g. $2 Freebet on top match"
              )}
              className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label
              htmlFor="promo-input"
              className="block text-xs font-semibold text-slate-700 mb-1.5"
            >
              {t(
                "Détail promo / bonus (optionnel)",
                "Promo / bonus detail (optional)"
              )}
            </label>
            <input
              id="promo-input"
              type="text"
              value={promoNote}
              onChange={(e) => onChangePromoNote(e.target.value)}
              placeholder={t(
                "Ex : Bonus dépôt 100 % Mobile Money",
                "e.g. 100% Mobile Money deposit bonus"
              )}
              className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3.5 py-2.5 text-sm text-slate-900 focus:border-slate-900 focus:bg-white focus:outline-none"
            />
          </div>
        </div>
      </div>

      <div className="flex items-center justify-end gap-3 pt-2">
        <button
          type="submit"
          disabled={generating}
          className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-5 py-3 text-sm font-semibold text-white shadow-sm hover:bg-slate-800 disabled:opacity-60 transition-colors"
        >
          {generating ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              {t(
                "Génération en cours (IA + PDF + Excel)...",
                "Generating (AI + PDF + Excel)..."
              )}
            </>
          ) : (
            <>
              <Sparkles className="h-4 w-4 text-rose-400" />
              {t("Générer la campagne IA", "Generate AI campaign")}
            </>
          )}
        </button>
      </div>
    </form>
  );
}
