import assert from "node:assert/strict";
import { describe, it, beforeEach } from "node:test";

import { getCache, invalidateCache, setCache } from "../src/lib/swrCache.ts";
import {
  clearSession,
  getBrandLogoPath,
  readSession,
  saveSession,
  type StoredSession,
} from "../src/lib/session.ts";

function createMemoryStorage() {
  const store = new Map<string, string>();
  return {
    getItem(key: string) {
      return store.has(key) ? store.get(key)! : null;
    },
    setItem(key: string, value: string) {
      store.set(key, String(value));
    },
    removeItem(key: string) {
      store.delete(key);
    },
    clear() {
      store.clear();
    },
    dump() {
      return Object.fromEntries(store.entries());
    },
  };
}

const sampleSession: StoredSession = {
  token: "tok_test_123",
  user: {
    id: "usr_1",
    email: "manager@bet-platform-1.local",
    full_name: "Manager Test",
    role: "brand_manager",
    tenant_slug: "plateforme-bet-1",
  },
  tenant: {
    id: "ten_primebet_zw",
    slug: "plateforme-bet-1",
    name: "Plateforme Bet 1",
    domain: "bet-platform-1.local",
    country_code: "ZW",
    currency: "USD",
    primary_color: "#B10036",
    secondary_color: "#18181B",
    payment_methods: ["EcoCash"],
    scraper_adapter: "legal_sports_feed",
    is_active: true,
  },
};

describe("swrCache", () => {
  beforeEach(() => {
    invalidateCache();
  });

  it("stores, reads, and invalidates entries by prefix", () => {
    setCache("dashboard:plateforme-bet-1", { total: 100 });
    setCache("matches:plateforme-bet-1", { count: 50 });

    assert.deepEqual(getCache("dashboard:plateforme-bet-1"), { total: 100 });
    invalidateCache("dashboard:");
    assert.equal(getCache("dashboard:plateforme-bet-1"), null);
    assert.deepEqual(getCache("matches:plateforme-bet-1"), { count: 50 });

    invalidateCache();
    assert.equal(getCache("matches:plateforme-bet-1"), null);
  });
});

describe("session storage & legacy migration", () => {
  let localMock: ReturnType<typeof createMemoryStorage>;
  let sessionMock: ReturnType<typeof createMemoryStorage>;

  beforeEach(() => {
    localMock = createMemoryStorage();
    sessionMock = createMemoryStorage();
    (globalThis as unknown as { window: unknown }).window = {
      localStorage: localMock,
      sessionStorage: sessionMock,
    };
  });

  it("uses sessionStorage when rememberMe is false and localStorage when true", () => {
    saveSession(sampleSession, false);
    assert.equal(localMock.getItem("kora_session"), null);
    assert.ok(sessionMock.getItem("kora_session"));
    assert.equal(readSession()?.token, "tok_test_123");

    saveSession(sampleSession, true);
    assert.equal(sessionMock.getItem("kora_session"), null);
    assert.ok(localMock.getItem("kora_session"));
    assert.equal(readSession()?.rememberMe, true);

    clearSession();
    assert.equal(readSession(), null);
  });

  it("migrates legacy koraiq_session and flexbet_v2_session transparently to kora_session", () => {
    localMock.setItem(
      "koraiq_session",
      JSON.stringify({ ...sampleSession, rememberMe: true })
    );

    const fromKoraIq = readSession();
    assert.equal(fromKoraIq?.token, "tok_test_123");
    assert.equal(localMock.getItem("koraiq_session"), null);
    assert.ok(localMock.getItem("kora_session"));

    clearSession();
    localMock.setItem(
      "flexbet_v2_session",
      JSON.stringify({ ...sampleSession, rememberMe: true })
    );

    const migrated = readSession();
    assert.equal(migrated?.token, "tok_test_123");
    assert.equal(localMock.getItem("flexbet_v2_session"), null);
    assert.ok(localMock.getItem("kora_session"));
  });

  it("returns the expected brand logo path", () => {
    assert.equal(getBrandLogoPath("plateforme-bet-1"), "/brands/kora.png?v=2");
    assert.equal(getBrandLogoPath("plateforme-bet-2"), "/brands/platform-2.png");
  });
});
