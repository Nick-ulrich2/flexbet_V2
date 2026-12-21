"use client";

import {
  AlertTriangle,
  Check,
  Copy,
  Loader2,
  Save,
  Smartphone,
} from "lucide-react";

import { useLanguage } from "@/lib/i18n";

interface CampaignSmsPanelProps {
  brandName: string;
  smsDraft: string;
  smsCharCount: number;
  smsSegments: number;
  hasPromoTag: boolean;
  savingSms: boolean;
  copiedSms: boolean;
  onChangeSms: (value: string) => void;
  onSaveSms: () => void;
  onCopySms: () => void;
}

/**
 * Colonne gauche de la page `/campaigns` : aperçu téléphone + édition du SMS.
 *
 * CONTEXTE DANS LE PROJET :
 * - Parent qui fournit les données : `frontend/src/app/campaigns/page.tsx`.
 * - Ce que ça permet : relire le SMS généré par Gemini dans un aperçu mobile réaliste,
 *   modifier le texte, enregistrer (`PATCH /campaigns/{id}/sms`) puis le copier.
 * - Le badge `X / 160 car. · N SMS` aide le marketeur à éviter de payer plusieurs SMS.
 */
export function CampaignSmsPanel({
  brandName,
  smsDraft,
  smsCharCount,
  smsSegments,
  hasPromoTag,
  savingSms,
  copiedSms,
  onChangeSms,
  onSaveSms,
  onCopySms,
}: CampaignSmsPanelProps) {
  const { t } = useLanguage();

  return (
    <section className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-rose-50 text-[#DC2626]">
            <Smartphone className="h-4 w-4" />
          </span>
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              {t("Espace SMS prêt à envoyer", "Ready-to-send SMS Space")}
            </h3>
            <p className="text-[11px] text-slate-500">
              {t(
                "Aperçu direct + édition avant copie",
                "Live mobile preview + edit before copy"
              )}
            </p>
          </div>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
            smsSegments <= 1
              ? "bg-emerald-50 text-emerald-700"
              : "bg-amber-50 text-amber-800"
          }`}
        >
          {smsCharCount} / 160 car. · {smsSegments} SMS
        </span>
      </div>

      {/* Aperçu réaliste téléphone mobile */}
      <div className="rounded-2xl border border-slate-200 bg-slate-100/80 overflow-hidden">
        <div className="bg-slate-900 px-3.5 py-2 flex items-center justify-between text-white">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-emerald-400" />
            <span className="text-xs font-semibold tracking-wide">{brandName}</span>
          </div>
          <span className="text-[10px] text-slate-400">
            {t("Aperçu mobile", "Mobile preview")}
          </span>
        </div>
        <div className="p-3.5">
          <div className="rounded-2xl rounded-tl-sm bg-white border border-slate-200 px-3.5 py-3 shadow-xs">
            <p className="text-xs sm:text-[13px] text-slate-800 whitespace-pre-wrap leading-relaxed">
              {smsDraft || t("(SMS vide)", "(Empty SMS)")}
            </p>
          </div>
        </div>
      </div>

      {hasPromoTag && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900 flex items-start gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
          <span>
            {t(
              "Pensez à remplacer la balise promo entre crochets par votre offre active avant envoi.",
              "Remember to replace the bracketed promo placeholder with your active offer before sending."
            )}
          </span>
        </div>
      )}

      <div>
        <label
          htmlFor="sms-editor"
          className="block text-xs font-semibold text-slate-700 mb-1.5"
        >
          {t("Modifier le texte du SMS", "Edit SMS message text")}
        </label>
        <textarea
          id="sms-editor"
          rows={4}
          value={smsDraft}
          onChange={(e) => onChangeSms(e.target.value)}
          className="w-full rounded-xl border border-slate-300 bg-[#FCFBFA] px-3 py-2.5 text-sm text-slate-800 focus:border-slate-900 focus:bg-white focus:outline-none"
        />
      </div>

      <div className="flex items-center gap-2.5">
        <button
          type="button"
          onClick={onSaveSms}
          disabled={savingSms || !smsDraft.trim()}
          className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-60"
        >
          {savingSms ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Save className="h-3.5 w-3.5" />
          )}
          {t("Enregistrer", "Save")}
        </button>

        <button
          type="button"
          onClick={onCopySms}
          className="flex-1 inline-flex items-center justify-center gap-2 rounded-xl bg-slate-900 px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-slate-800"
        >
          {copiedSms ? (
            <>
              <Check className="h-3.5 w-3.5 text-emerald-400" />
              {t("SMS copié !", "SMS copied!")}
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              {t("Copier le SMS", "Copy SMS")}
            </>
          )}
        </button>
      </div>
    </section>
  );
}
