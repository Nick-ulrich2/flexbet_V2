"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import {
  LayoutGrid,
  LogOut,
  Mail,
  Menu,
  Search,
  Sparkles,
  Trophy,
  X,
} from "lucide-react";

import { logoutSession } from "@/lib/api";
import { clearSession } from "@/lib/session";
import type { AuthUser, Tenant } from "@/lib/types";

interface AppShellProps {
  tenant: Tenant;
  user: AuthUser;
  token: string;
  searchValue?: string;
  onSearchChange?: (value: string) => void;
  searchPlaceholder?: string;
  children: React.ReactNode;
}

const NAV_ITEMS = [
  { href: "/dashboard", label: "Vue d'ensemble", icon: LayoutGrid },
  { href: "/matches", label: "Matchs à venir", icon: Trophy },
  { href: "/campaigns", label: "Campagnes & SMS", icon: Sparkles },
  { href: "/emails", label: "Rapports e-mail", icon: Mail },
];

/**
 * Cadre sombre partagé (sidebar gauche + barre haute de recherche + profil marque),
 * inspiré de l'interface sombre CryptoSphere adaptée à l'univers FlexBet.
 */
export function AppShell({
  tenant,
  user,
  token,
  searchValue = "",
  onSearchChange,
  searchPlaceholder = "Rechercher un joueur ou un motif...",
  children,
}: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  const initials = (user.full_name || user.email || "FB")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join("");

  async function handleLogout() {
    setLoggingOut(true);
    try {
      await logoutSession(token);
    } catch {
      // Ignore already-expired tokens and clear local session cleanly.
    }
    clearSession();
    router.replace("/login");
  }

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-[#0D1017] px-4 py-6 text-[#E5E7EB]">
      <div>
        {/* Logo maison mère FlexBet sur pastille claire lisible + badge marque active */}
        <div className="px-2">
          <Link
            href="/dashboard"
            className="inline-flex items-center rounded-xl bg-white px-3 py-2 shadow-sm"
          >
            <Image
              src="/brands/flexbet.png"
              alt="FlexBet"
              width={180}
              height={42}
              priority
              className="h-7 w-auto object-contain"
            />
          </Link>

          <div className="mt-4 flex items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3 py-2 text-xs text-[#D1D5DB]">
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: tenant.primary_color || "#B10036" }}
            />
            <span className="truncate font-medium text-white">
              {tenant.name}
            </span>
          </div>
        </div>

        {/* Menu principal */}
        <nav aria-label="Navigation principale" className="mt-7 space-y-1.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`group relative flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm transition-colors ${
                  active
                    ? "bg-white/[0.07] font-semibold text-white"
                    : "font-medium text-[#8B93A7] hover:bg-white/[0.04] hover:text-white"
                }`}
              >
                {active && (
                  <span
                    aria-hidden="true"
                    className="absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-[#B10036]"
                  />
                )}
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active
                      ? "text-[#FB7185]"
                      : "text-[#6B7280] group-hover:text-white"
                  }`}
                />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      {/* Profil utilisateur & Déconnexion */}
      <div className="space-y-3 border-t border-white/[0.07] pt-4">
        <div className="flex items-center gap-3 rounded-xl px-2 py-1.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#B10036]/20 text-xs font-semibold text-[#FDA4AF] ring-1 ring-[#B10036]/40">
            {initials || "FB"}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-white">
              {user.full_name}
            </p>
            <p className="truncate text-[11px] text-[#8B93A7]">{user.email}</p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => void handleLogout()}
          disabled={loggingOut}
          className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3.5 py-2.5 text-xs font-medium text-[#D1D5DB] transition-colors hover:border-[#B10036]/50 hover:bg-[#B10036]/15 hover:text-white disabled:opacity-60"
        >
          <LogOut className="h-4 w-4 shrink-0" />
          <span>{loggingOut ? "Déconnexion..." : "Déconnexion"}</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#090B10] text-[#F4F5F7] flex">
      {/* Sidebar desktop fixe */}
      <aside className="hidden lg:block lg:w-64 lg:shrink-0 border-r border-white/[0.06]">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Tiroir mobile */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 w-72 max-w-[85vw] border-r border-white/[0.08]">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Fermer le menu"
              className="absolute right-3 top-3 rounded-lg p-1.5 text-[#9CA3AF] hover:bg-white/10 hover:text-white"
            >
              <X className="h-5 w-5" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Colonne principale */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Barre du haut façon CryptoSphere */}
        <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-white/[0.06] bg-[#090B10]/90 px-4 backdrop-blur-md sm:px-8">
          <div className="flex flex-1 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Ouvrir le menu"
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-white/[0.08] bg-[#121620] text-[#D1D5DB] lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            {onSearchChange ? (
              <div className="relative w-full max-w-md">
                <Search
                  aria-hidden="true"
                  className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6B7280]"
                />
                <input
                  type="search"
                  value={searchValue}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder={searchPlaceholder}
                  aria-label={searchPlaceholder}
                  className="w-full rounded-xl border border-white/[0.08] bg-[#121620] py-2 pl-10 pr-4 text-xs sm:text-sm text-white placeholder:text-[#6B7280] focus:border-[#B10036] focus:outline-none"
                />
              </div>
            ) : (
              <div className="text-xs font-medium text-[#8B93A7]">
                Espace de travail ·{" "}
                <span className="text-white">{tenant.name}</span>
              </div>
            )}
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden sm:inline-flex items-center gap-2 rounded-full border border-white/[0.08] bg-[#121620] px-3 py-1 text-xs font-medium text-[#D1D5DB]">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: tenant.primary_color || "#B10036" }}
              />
              {tenant.name}
            </span>
            <div className="flex h-9 w-9 items-center justify-center rounded-full bg-[#121620] text-xs font-semibold text-white ring-1 ring-white/[0.12]">
              {initials || "FB"}
            </div>
          </div>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-8 sm:py-8">{children}</main>
      </div>
    </div>
  );
}
