"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { useLanguage } from "@/lib/i18n";
import { readSession } from "@/lib/session";

export default function HomePage() {
  const router = useRouter();
  const { t } = useLanguage();

  useEffect(() => {
    const session = readSession();
    router.replace(session ? "/dashboard" : "/login");
  }, [router]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
      {t("Redirection vers votre espace...", "Redirecting to your workspace...")}
    </main>
  );
}
