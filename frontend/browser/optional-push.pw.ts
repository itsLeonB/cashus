import { z } from "zod";
import { test, expect } from "./fixtures";

for (const { key, scenario, name } of [
  { key: "absent", scenario: "existing", name: "absent key disables push" },
  { key: "empty", scenario: "existing", name: "empty key disables push" },
  { key: "configured", scenario: "", name: "configured key creates a subscription" },
  { key: "configured", scenario: "existing", name: "configured key reuses a subscription" },
  { key: "configured", scenario: "unsupported", name: "unsupported browser cannot subscribe" },
] as const) {
  test(name, async ({ page, servers, api }) => {
    await page.goto(servers[key] + `browser/__fixtures__/push-notifications.html?${scenario}`);
    const state = async () => {
      const raw: unknown = JSON.parse(await page.locator("#push-state").innerText());
      return z.object({ isEnabled: z.boolean(), isSupported: z.boolean() }).parse(raw);
    };
    await expect(page.locator("#push-state")).toBeAttached();
    if (scenario !== "unsupported") await expect.poll(async () => (await state()).isSupported).toBe(true);
    expect((await state()).isEnabled).toBe(key === "configured");
    await expect(page.getByText("Push Notifications", { exact: true })).toHaveCount(key === "configured" ? 1 : 0);
    await expect(page.getByText("not supported", { exact: false })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Reset Password", exact: true })).toBeVisible();
    if (key === "configured" && scenario !== "unsupported") {
      await page.getByRole("button", { name: "Enable", exact: true }).click();
      await expect(page.getByText("You are receiving notifications", { exact: false })).toBeVisible();
      await expect.poll(() => api.calls.filter(call => call.path.endsWith("/push/subscribe")).length).toBe(1);
      expect(await page.evaluate(() => window.pushCalls)).toEqual({ permission: 1, subscriptionReads: 1, subscriptions: scenario === "existing" ? 0 : 1 });
      expect(api.calls.filter(call => call.path.endsWith("/push/subscribe")).map(({ path, body }) => ({ path, body }))).toEqual([
        { path: "/api/v1/push/subscribe", body: { endpoint: "https://push.example/device", keys: { p256dh: "public", auth: "auth" } } },
      ]);
    } else {
      if (key === "configured") await expect(page.getByRole("button", { name: "Enable", exact: true })).toBeDisabled();
      await page.locator("#enable-probe").click();
      expect(await page.evaluate(() => window.pushCalls)).toEqual({ permission: 0, subscriptionReads: 0, subscriptions: 0 });
      expect(api.calls.some(call => call.path.endsWith("/push/subscribe"))).toBe(false);
    }
  });
}
