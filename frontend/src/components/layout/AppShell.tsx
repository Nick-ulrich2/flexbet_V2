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
  children: React.ReactNode;
}

const NAV_ITEMS = [
  { href: "/dashboard", label: "Vue d'ensemble", icon: LayoutGrid },
  { href: "/matches", label: "Matchs à venir", icon: Trophy },
  { href: "/campaigns", label: "Campagnes & SMS", icon: Sparkles },
  { href: "/emails", label: "Rapports e-mail", icon: Mail },
];

/**
 * Cadre Option A : sidebar sombre à gauche + zone principale claire (#FCFBFA).
 * Pas de barre supérieure sur ordinateur (seulement un bouton menu compact sur mobile).
 */
export function AppShell({
  tenant,
  user,
  token,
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
    <div className="flex h-full flex-col justify-between bg-[#0B0A0E] px-4 py-6 text-[#E5E7EB]">
      <div>
        <div className="px-2">
          <Link
            href="/dashboard"
            className="inline-flex items-center rounded-xl bg-[#FCFBFA] px-3 py-2 shadow-sm"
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

          <div className="mt-4 flex items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.04] px-3 py-2 text-xs text-[#D1D5DB]">
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: tenant.primary_color || "#B10036" }}
            />
            <span className="truncate font-medium text-white">
              {tenant.name}
            </span>
          </div>
        </div>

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
                    ? "bg-white/[0.08] font-semibold text-white"
                    : "font-medium text-[#9CA3AF] hover:bg-white/[0.04] hover:text-white"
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

      <div className="space-y-3 border-t border-white/[0.08] pt-4">
        <div className="flex items-center gap-3 rounded-xl px-2 py-1.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#B10036]/25 text-xs font-semibold text-[#FDA4AF] ring-1 ring-[#B10036]/45">
            {initials || "FB"}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-white">
              {user.full_name}
            </p>
            <p className="truncate text-[11px] text-[#9CA3AF]">{user.email}</p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => void handleLogout()}
          disabled={loggingOut}
          className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2.5 text-xs font-medium text-[#E5E7EB] transition-colors hover:border-[#B10036]/60 hover:bg-[#B10036]/20 hover:text-white disabled:opacity-60"
        >
          <LogOut className="h-4 w-4 shrink-0" />
          <span>{loggingOut ? "Déconnexion..." : "Déconnexion"}</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#FCFBFA] text-[#121215]">
      {/* Sidebar sombre fixe sur desktop */}
      <aside className="hidden lg:block lg:w-64 lg:shrink-0 border-r border-[#1F2430]">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Tiroir mobile */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-[#121215]/60 backdrop-blur-xs"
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

      {/* Colonne principale sans barre supérieure sur desktop */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between border-b border-[#E5E7EB] bg-white/95 px-4 backdrop-blur-md lg:hidden">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            aria-label="Ouvrir le menu"
            className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#D1D5DB] bg-white text-[#121215]"
          >
            <Menu className="h-4 w-4" />
          </button>
          <span className="text-xs font-semibold text-[#121215]">
            {tenant.name}
          </span>
        </header>

        <main className="flex-1 px-4 py-6 sm:px-8 sm:py-8">{children}</main>
      </div>
    </div>
  );
}
