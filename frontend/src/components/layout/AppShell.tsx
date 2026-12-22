"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Building2,
  LayoutGrid,
  LogOut,
  Mail,
  Menu,
  Sparkles,
  Trophy,
  X,
} from "lucide-react";

import { LanguageSwitcher } from "@/components/i18n/LanguageSwitcher";
import { fetchTenants, logoutSession } from "@/lib/api";
import { useLanguage } from "@/lib/i18n";
import { clearSession, readSession, saveSession } from "@/lib/session";
import { getCache, invalidateCache, setCache } from "@/lib/swrCache";
import type { AuthUser, Tenant } from "@/lib/types";

interface AppShellProps {
  tenant: Tenant;
  user: AuthUser;
  token: string;
  children: React.ReactNode;
}

/**
 * Cadre principal affiché autour de toutes les pages connectées (barre latérale + contenu).
 *
 * CONTEXTE DANS LE PROJET :
 * - Qui utilise ce fichier ? `/dashboard`, `/matches`, `/campaigns`, `/emails` et `/platforms`.
 * - Ce qu'il gère : la navigation, le sélecteur de langue FR/EN, le bouton de déconnexion
 *   (appelle `POST /api/v1/auth/logout` puis vide la session) et le changement de plateforme
 *   réservé à l'administrateur groupe (`group_admin`).
 * - En cas de bug de menu ou de plateforme absente, vérifier `fetchTenants()` et `user.role`.
 */
export function AppShell({ tenant, user, token, children }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { t } = useLanguage();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [availableTenants, setAvailableTenants] = useState<Tenant[]>([]);

  const isGroupAdmin = user.role === "group_admin";

  const navItems = [
    { href: "/dashboard", label: t("Vue d'ensemble", "Overview"), icon: LayoutGrid },
    { href: "/matches", label: t("Matchs & Cotes", "Matches & Odds"), icon: Trophy },
    { href: "/campaigns", label: t("Campagnes & SMS", "Campaigns & SMS"), icon: Sparkles },
    { href: "/emails", label: t("Rapports e-mail", "Email Reports"), icon: Mail },
    ...(isGroupAdmin
      ? [{ href: "/platforms", label: t("Plateformes", "Platforms"), icon: Building2 }]
      : []),
  ];

  useEffect(() => {
    if (!isGroupAdmin) return;
    let cancelled = false;
    async function loadBrands() {
      await Promise.resolve();
      const cached = getCache<Tenant[]>("tenants:list");
      if (cached && !cancelled) {
        setAvailableTenants(cached);
      }
      try {
        const list = await fetchTenants();
        setCache("tenants:list", list);
        if (!cancelled) {
          setAvailableTenants(list);
        }
      } catch {
        // Fallback silently to the active tenant if /tenants fails.
      }
    }
    void loadBrands();
    return () => {
      cancelled = true;
    };
  }, [isGroupAdmin]);

  function handleBrandSwitch(nextSlug: string) {
    const nextTenant = availableTenants.find((item) => item.slug === nextSlug);
    const current = readSession();
    if (!nextTenant || !current) return;
    invalidateCache();
    saveSession(
      {
        token: current.token,
        user: { ...current.user, tenant_slug: nextTenant.slug },
        tenant: nextTenant,
        rememberMe: current.rememberMe,
      },
      current.rememberMe
    );
    window.location.reload();
  }

  const initials = (user.full_name || user.email || "KR")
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
    invalidateCache();
    router.replace("/login");
  }

  const roleSubtitle = user.email.endsWith(".local")
    ? isGroupAdmin
      ? t("Administrateur Groupe", "Group Administrator")
      : t("Responsable Marketing", "Marketing Manager")
    : user.email;

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-white px-4 py-6 text-[#121215]">
      <div>
        <div className="px-3.5 pb-1">
          <Link href="/dashboard" className="inline-flex items-center py-1">
            <Image
              src="/brands/kora.png?v=2"
              alt="Kora"
              width={180}
              height={42}
              priority
              unoptimized
              className="h-8 w-auto object-contain"
            />
          </Link>
        </div>

        {isGroupAdmin && availableTenants.length > 1 ? (
          <div className="mt-4">
            <label
              htmlFor="admin-brand-switch"
              className="mb-1 block px-1 text-[10px] font-semibold uppercase tracking-wider text-[#6B7280]"
            >
              {t("Plateforme active", "Active platform")}
            </label>
            <select
              id="admin-brand-switch"
              value={tenant.slug}
              onChange={(e) => handleBrandSwitch(e.target.value)}
              className="w-full cursor-pointer rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] px-3.5 py-2.5 text-xs font-medium text-[#121215] focus:border-[#B10036] focus:bg-white focus:outline-none"
            >
              {availableTenants.map((item) => (
                <option
                  key={item.id}
                  value={item.slug}
                  className="bg-white text-[#121215]"
                >
                  {item.name}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <div className="mt-4 flex items-center gap-3 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] px-3.5 py-2.5 text-xs text-[#374151]">
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full"
              style={{ backgroundColor: tenant.primary_color || "#B10036" }}
            />
            <span className="truncate font-semibold text-[#121215]">
              {tenant.name}
            </span>
          </div>
        )}

        <nav
          aria-label={t("Navigation principale", "Main navigation")}
          className="mt-7 space-y-1.5"
        >
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMobileOpen(false)}
                className={`group relative flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-sm transition-colors ${
                  active
                    ? "bg-[#B10036]/[0.07] font-semibold text-[#B10036]"
                    : "font-medium text-[#4B5563] hover:bg-[#F3F4F6] hover:text-[#121215]"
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
                      ? "text-[#B10036]"
                      : "text-[#6B7280] group-hover:text-[#121215]"
                  }`}
                />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      <div className="space-y-3 border-t border-[#E5E7EB] pt-4">
        <LanguageSwitcher dropUp />

        <div className="flex items-center gap-3 rounded-xl px-3.5 py-1.5">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#B10036]/10 text-xs font-semibold text-[#B10036] ring-1 ring-[#B10036]/25">
            {initials || "KR"}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-[#121215]">
              {user.full_name}
            </p>
            <p className="truncate text-[11px] text-[#6B7280]">{roleSubtitle}</p>
          </div>
        </div>

        <button
          type="button"
          onClick={() => void handleLogout()}
          disabled={loggingOut}
          className="flex w-full cursor-pointer items-center gap-2.5 rounded-xl border border-[#E5E7EB] bg-[#F9FAFB] px-3.5 py-2.5 text-xs font-medium text-[#374151] transition-colors hover:border-[#B10036]/40 hover:bg-[#B10036]/5 hover:text-[#B10036] disabled:opacity-60"
        >
          <LogOut className="h-4 w-4 shrink-0" />
          <span>
            {loggingOut
              ? t("Déconnexion...", "Signing out...")
              : t("Déconnexion", "Sign out")}
          </span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#FCFBFA] text-[#121215]">
      <aside className="hidden lg:block lg:w-64 lg:shrink-0 border-r border-[#E5E7EB] bg-white">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-[#121215]/45 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 w-72 max-w-[85vw] border-r border-[#E5E7EB] bg-white">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label={t("Fermer le menu", "Close menu")}
              className="absolute right-3 top-3 rounded-lg p-1.5 text-[#6B7280] hover:bg-[#F3F4F6] hover:text-[#121215]"
            >
              <X className="h-5 w-5" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-2 border-b border-[#E5E7EB] bg-white/95 px-4 backdrop-blur-md lg:hidden">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label={t("Ouvrir le menu", "Open menu")}
              className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#D1D5DB] bg-white text-[#121215]"
            >
              <Menu className="h-4 w-4" />
            </button>
            <Image
              src="/brands/kora.png?v=2"
              alt="Kora"
              width={96}
              height={24}
              unoptimized
              className="h-5 w-auto object-contain"
            />
            <span className="text-xs font-semibold text-[#121215]">
              {tenant.name}
            </span>
          </div>

          <LanguageSwitcher compact />
        </header>

        <main className="flex-1 px-4 py-6 sm:px-8 sm:py-8">{children}</main>
      </div>
    </div>
  );
}
