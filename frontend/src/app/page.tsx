"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { readSession } from "@/lib/session";

export default function HomePage() {
  const router = useRouter();

  useEffect(() => {
    const session = readSession();
    router.replace(session ? "/dashboard" : "/login");
  }, [router]);

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#FCFBFA] text-sm text-[#6B7280]">
      Redirection vers votre espace...
    </main>
  );
}
