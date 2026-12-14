"use client";

import type { Tenant } from "@/lib/types";

interface LoginArtworkPanelProps {
  selectedTenant: Tenant | null;
}

/**
 * Panneau visuel éditorial (50% gauche desktop, bandeau sur mobile)
 * inspiré des rubans de soie lumineux, teinté selon la marque sélectionnée.
 */
export function LoginArtworkPanel({ selectedTenant }: LoginArtworkPanelProps) {
  const isSecondBrand = selectedTenant?.slug === "plateforme-bet-2";
  const primaryHex = selectedTenant?.primary_color || "#B10036";
  const brandLabel = selectedTenant?.name || "Plateforme Multi-Marques";
  const currencyLabel = selectedTenant?.currency || "USD";

  return (
    <section
      aria-label="Présentation FlexBet Retention AI"
      className="relative flex min-h-[260px] lg:min-h-full w-full flex-col justify-between overflow-hidden rounded-[24px] lg:rounded-[28px] bg-[#0B0A0E] p-7 sm:p-10 lg:p-12 text-[#FCFBFA] shadow-[0_24px_70px_-24px_rgba(18,18,21,0.45)]"
    >
      {/* Dégradés fluides et rubans vectoriels en arrière-plan */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        <div
          className="animate-silk-drift absolute -inset-10 transition-opacity duration-500"
          style={{
            background: isSecondBrand
              ? `radial-gradient(68% 58% at 22% 24%, rgba(37, 99, 235, 0.52) 0%, transparent 64%),
                 radial-gradient(62% 52% at 78% 36%, rgba(177, 0, 54, 0.72) 0%, transparent 62%),
                 radial-gradient(75% 65% at 52% 84%, rgba(24, 24, 27, 0.95) 0%, transparent 70%)`
              : `radial-gradient(68% 58% at 20% 24%, rgba(177, 0, 54, 0.82) 0%, transparent 64%),
                 radial-gradient(60% 52% at 82% 38%, rgba(225, 29, 72, 0.56) 0%, transparent 60%),
                 radial-gradient(64% 58% at 58% 66%, rgba(49, 46, 129, 0.52) 0%, transparent 65%)`,
          }}
        />

        <svg
          viewBox="0 0 900 1000"
          preserveAspectRatio="none"
          aria-hidden="true"
          className="absolute inset-0 h-full w-full opacity-90"
        >
          <defs>
            <linearGradient id="silkRibbonOne" x1="0%" y1="15%" x2="100%" y2="85%">
              <stop offset="0%" stopColor={primaryHex} stopOpacity="0.95" />
              <stop offset="48%" stopColor="#E11D48" stopOpacity="0.72" />
              <stop offset="82%" stopColor="#3B82F6" stopOpacity="0.48" />
              <stop offset="100%" stopColor="#0B0A0E" stopOpacity="0.1" />
            </linearGradient>
            <linearGradient id="silkRibbonTwo" x1="100%" y1="0%" x2="0%" y2="100%">
              <stop offset="0%" stopColor="#FB7185" stopOpacity="0.58" />
              <stop offset="45%" stopColor={primaryHex} stopOpacity="0.65" />
              <stop offset="100%" stopColor="#1E1B4B" stopOpacity="0.35" />
            </linearGradient>
          </defs>

          <path
            d="M -80 120 C 180 260, 480 40, 960 280 L 960 470 C 540 310, 210 470, -80 340 Z"
            fill="url(#silkRibbonOne)"
          />
          <path
            d="M -60 270 C 230 390, 560 200, 980 410 L 980 560 C 590 420, 220 590, -60 460 Z"
            fill="url(#silkRibbonTwo)"
            opacity="0.78"
          />
          <path
            d="M -40 420 C 260 540, 580 390, 960 570 L 960 660 C 560 510, 240 660, -40 540 Z"
            fill="rgba(255,255,255,0.08)"
          />
          <path
            d="M -60 720 C 220 650, 560 760, 960 680 L 960 1020 L -60 1020 Z"
            fill="rgba(11, 10, 14, 0.72)"
          />
        </svg>

        <div
          className="absolute inset-0"
          style={{
            background:
              "linear-gradient(180deg, rgba(11,10,14,0.35) 0%, rgba(11,10,14,0.08) 42%, rgba(11,10,14,0.88) 100%)",
          }}
        />
      </div>

      {/* Eyebrow éditorial en haut */}
      <div className="relative z-10 flex items-center gap-4">
        <span className="text-[11px] font-medium uppercase tracking-[0.24em] text-white/90">
          Retention Intelligence
        </span>
        <span className="h-px w-20 sm:w-28 bg-white/35" />
      </div>

      {/* Titre éditorial en bas */}
      <div className="relative z-10 mt-10 lg:mt-auto space-y-4">
        <div className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-[11px] font-medium text-white/90 backdrop-blur-sm">
          <span
            className="h-2 w-2 rounded-full"
            style={{ backgroundColor: primaryHex }}
          />
          <span>
            {brandLabel} · {currencyLabel} · Horizon 21 jours
          </span>
        </div>

        <h2 className="font-serif text-[2.15rem] sm:text-[2.85rem] xl:text-[3.35rem] font-medium leading-[1.04] tracking-[-0.02em] text-white">
          Anticipez
          <br />
          le Décrochage
          <br />
          Avant l&apos;Heure.
        </h2>

        <p className="max-w-md text-xs sm:text-sm leading-relaxed text-white/75">
          Détectez les signaux faibles de perte d&apos;activité, priorisez la valeur
          à risque en {currencyLabel} et générez des campagnes ciblées par marque.
        </p>
      </div>
    </section>
  );
}
