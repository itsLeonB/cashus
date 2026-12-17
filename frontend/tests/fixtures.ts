import { test as base, expect } from "@playwright/test";
import { createServer, type ViteDevServer } from "vite";
import react from "@vitejs/plugin-react-swc";
import tailwindcss from "@tailwindcss/vite";
import path from "node:path";
import { z } from "zod";
import type { SplitReminder } from "../src/lib/api/types";

export { expect };
export const reminderBody = z.strictObject({ description: z.string(), mealDate: z.iso.datetime() });
type Call = { path: string; search: string; method: string; body: unknown; headers: Record<string, string> };
export type MockApi = {
  viewer: "me" | "friend";
  loginFailure: boolean;
  calls: Call[];
  fail: number;
  hold: boolean;
  release: () => void;
  holdDetail: boolean;
  detailUnavailable: boolean;
  releaseDetail: () => void;
  completed: number;
  name: string;
  balances: Record<string, { netBalance: string }>;
  longNames: boolean;
  registered: boolean;
  linked: boolean;
  link: () => void;
  associateFailure: boolean;
};

type Servers = Record<"absent" | "empty" | "configured", string>;
export const test = base.extend<{ api: MockApi; authState: "present" | "anonymous" | "expired" }, { servers: Servers }>({
  authState: ["present", { option: true }],
  // Playwright requires destructuring for fixture dependency discovery.
  // oxlint-disable-next-line no-empty-pattern
  servers: [async ({}, use) => {
    const running: ViteDevServer[] = [];
    const urls: Servers = { absent: "", empty: "", configured: "" };
    try {
      for (const key of ["absent", "empty", "configured"] as const) {
        // Ignore both .env files and exported VITE_* values, including future keys.
        const server = await createServer({
          configFile: false, envDir: false, envPrefix: [], mode: "browser-test",
          cacheDir: `node_modules/.vite-browser-${key}`,
          define: Object.fromEntries(Object.entries({
            MODE: "browser-test", DEV: true, PROD: false, SSR: false, BASE_URL: "/",
            VITE_APP_ENV: "test", VITE_API_BASE_URL: "http://cashus-api.invalid/api",
            VITE_SITE_URL: "http://cashus-browser.invalid",
            VITE_VAPID_PUBLIC_KEY: key === "absent" ? undefined : key === "empty" ? "" : "AQID",
            VITE_FARO_COLLECTOR_URL: undefined, VITE_FLAGSMITH_ENVIRONMENT_ID: undefined,
            VITE_TURNSTILE_SITE_KEY: undefined, VITE_USERJOT_PROJECT_ID: undefined,
            VITE_SUBSCRIPTION_PURCHASE_ENABLED: "false", VITE_SUPPORT_EMAIL: "support@example.test",
          }).map(([name, value]) => [`import.meta.env.${name}`, JSON.stringify(value) ?? "undefined"])),
          plugins: [react(), tailwindcss()],
          resolve: { alias: { "@": path.resolve("src") } },
          server: { host: "127.0.0.1", port: 0, hmr: false },
        });
        running.push(server);
        await server.listen();
        const url = server.resolvedUrls?.local[0];
        if (!url) throw new Error("Vite did not expose a local URL");
        urls[key] = url;
      }
      await use(urls);
    } finally { await Promise.all(running.map(server => server.close())); }
  }, { scope: "worker" }],
  api: [async ({ context, servers, authState }, use) => {
    let signedIn = authState === "present";
    const api: MockApi = {
      viewer: "me", loginFailure: false, calls: [], fail: 500, hold: false, release: () => {}, completed: 0,
      name: "Test Friend", balances: { IDR: { netBalance: "1000000" } }, longNames: false,
      registered: false, linked: false, associateFailure: false, holdDetail: false, detailUnavailable: false, releaseDetail: () => {},
      link: () => {
        api.linked = true;
        for (const reminder of reminders) {
          if (reminder.friendshipId === "anonymous") {
            reminder.friendshipId = "friendship";
            reminder.recipientProfileId = "friend";
          }
        }
      },
    };
    const unexpected: string[] = [];
    const meal = { friendshipId: "friendship", mealDate: null, createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z" };
    let nextReminder = 0;
    const reminders: SplitReminder[] = [
      { ...meal, id: "a", senderProfileId: "friend", recipientProfileId: "me", description: "Dinner" },
      { ...meal, id: "b", senderProfileId: "me", recipientProfileId: "friend", description: "Lunch" },
    ];
    await context.addInitScript(authState => {
      if (authState !== "anonymous") localStorage.setItem("csrfToken", "fixture-only");
    }, authState);
    await context.route("**/*", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();
      if (url.origin !== "http://cashus-api.invalid") {
        if (Object.values(servers).some(base => url.origin === new URL(base).origin) && !["fetch", "xhr"].includes(request.resourceType())) {
          await route.continue(); return;
        }
        if (!["fonts.googleapis.com", "cdn.userjot.com", "va.vercel-scripts.com"].includes(url.hostname)) {
          unexpected.push(`${method} ${url.origin}${url.pathname}`);
        }
        await route.abort(); return;
      }
      let body: unknown = null;
      if (request.postData()) body = JSON.parse(request.postData() ?? "null");
      const pathname = url.pathname;
      api.calls.push({ path: pathname, search: url.search, method, body, headers: request.headers() });
      const json = async (data: unknown, status = 200) => route.fulfill({ status, json: { data } });
      if (pathname === "/api/v1/auth/login" && method === "POST") {
        expect(body).toEqual({ email: "me@example.test", password: "password" });
        if (api.loginFailure) {
          await route.fulfill({ status: 401, json: { detail: "Invalid email or password" } }); return;
        }
        signedIn = true;
        await json({ message: "Logged in", csrfToken: "fixture-login" }); return;
      }
      if ((pathname === "/api/v1/profile" && method === "GET" && !signedIn) || (pathname === "/api/v1/auth/refresh" && method === "PUT")) {
        await route.fulfill({ status: 401, json: { detail: "Session expired" } }); return;
      }
      if ((pathname === "/api/v1/friendships/friend/split-reminders" ||
        (api.linked && /^\/api\/v1\/friendships\/anonymous(?:\/split-reminders)?$/.test(pathname))) && ["GET", "POST"].includes(method)) {
        await route.fulfill({ status: 404, json: { detail: "Friendship not found" } }); return;
      }
      if (/^\/api\/v1\/friendships\/(friendship|second|anonymous)\/split-reminders$/.test(pathname)) {
        if (method === "GET") {
          await json(reminders.filter(item => item.friendshipId === pathname.split("/")[4])); return;
        }
        if (method === "POST") {
          const data = reminderBody.parse(body);
          if (api.hold) await new Promise<void>(resolve => { api.release = resolve; });
          api.completed++;
          if (api.fail) {
            await route.fulfill({ status: api.fail, json: { detail: api.fail === 409 ? "This meal already has an open reminder." : "Lost response" } }); return;
          }
          const friendshipId = pathname.split("/")[4];
          const description = data.description.replace(/\p{White_Space}+/gu, " ").trim();
          const recipientProfileId = friendshipId === "anonymous" ? "anonymous-friend" : api.viewer === "me" ? "friend" : "me";
          if (reminders.some(item => item.senderProfileId === api.viewer && item.recipientProfileId === recipientProfileId &&
            item.description.replace(/\p{White_Space}+/gu, " ").trim().toLowerCase() === description.toLowerCase() &&
            item.mealDate !== null && Date.parse(item.mealDate) === Date.parse(data.mealDate))) {
            await route.fulfill({ status: 409, json: { detail: "This meal already has an open reminder." } }); return;
          }
          const sent = { ...meal, ...data, description, friendshipId, id: ++nextReminder === 1 ? "sent" : `sent-${nextReminder}`, senderProfileId: api.viewer, recipientProfileId };
          reminders.unshift(sent);
          await json(sent, 201); return;
        }
      }
      if (method === "DELETE" && /^\/api\/v1\/split-reminders\/(a|b|sent(?:-\d+)?)$/.test(pathname)) {
        if (api.hold) await new Promise<void>(resolve => { api.release = resolve; });
        if (api.fail === 500) { await route.fulfill({ status: 500, json: { detail: "Server error" } }); return; }
        const index = reminders.findIndex(item => pathname.endsWith(`/${item.id}`));
        const expectedFriendship = url.searchParams.get("friendshipId");
        if (index === -1 || (expectedFriendship !== null && reminders[index].friendshipId !== expectedFriendship)) {
          await route.fulfill({ status: 404, json: { detail: "Reminder not found" } }); return;
        }
        reminders.splice(index, 1);
        if (api.fail === 404) { await route.fulfill({ status: 404, json: { detail: "Reminder not found" } }); return; }
        await route.fulfill({ status: 204 }); return;
      }
      if (pathname === "/api/v1/push/subscribe" && method === "POST") {
        await route.fulfill({ status: 204 }); return;
      }
      if (pathname === "/api/v1/profile/associate" && method === "POST") {
        expect(body).toEqual({ realProfileId: "friend", anonProfileId: "anonymous-friend" });
        expect(api.registered).toBe(true);
        if (api.associateFailure) {
          await route.fulfill({ status: 500, json: { detail: "Could not link profiles" } }); return;
        }
        api.link();
        await route.fulfill({ status: 204 }); return;
      }
      if (method === "GET") {
        if (pathname === "/api/v1/split-reminders/11111111-1111-4111-8111-111111111111") {
          if (api.holdDetail) await new Promise<void>(resolve => { api.releaseDetail = resolve; });
          const reminder = reminders.find(item => item.id === "a");
          if (api.detailUnavailable || !reminder) {
            await route.fulfill({ status: 404, json: { detail: "Reminder not found" } }); return;
          }
          await json({ ...reminder, id: "11111111-1111-4111-8111-111111111111" }); return;
        }
        if (pathname === "/api/v1/profiles") {
          await json(api.registered ? [{ id: "friend", name: api.name, avatar: "" }] : []); return;
        }
        if (pathname === "/api/v1/profile") {
          await json({ id: api.viewer, name: api.longNames ? "Alexandria Extremely Long Name" : "Me", email: "me@example.test", isOnboarded: true, homeCurrency: "IDR", currentSubscription: { limits: { uploads: { canUpload: true, daily: { limit: 0 }, monthly: { limit: 0 } } } } }); return;
        }
        if (/^\/api\/v1\/friendships\/(friendship|second|anonymous)$/.test(pathname)) {
          await json({ friend: { profileId: pathname.endsWith("anonymous") ? "anonymous-friend" : api.viewer === "me" ? "friend" : "me", name: api.name, type: pathname.endsWith("anonymous") ? "ANON" : "REAL", slug: "test-friend", createdAt: "2026-01-01T00:00:00Z" }, balancesPerCurrency: api.balances }); return;
        }
        if (pathname === "/api/v1/debts/summary") { await json(api.balances); return; }
        if (["/api/v1/friend-requests/sent", "/api/v1/friend-requests/received", "/api/v1/notifications", "/api/v1/debts/recent", "/api/v1/group-expenses/recent", "/api/v1/friendships", "/api/v1/debts", "/api/v1/expenses", "/api/v1/transactions", "/api/v1/currencies", "/api/v1/transfer-methods", "/api/v1/profile/transfer-methods"].includes(pathname)) { await json([]); return; }
      }
      unexpected.push(`${method} ${pathname}`);
      await route.abort();
    });
    await use(api);
    expect(unexpected, "Unexpected requests (no API or external network escape allowed)").toEqual([]);
  }, { auto: true }],
});
