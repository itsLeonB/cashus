import type { Page } from "@playwright/test";
import { test, expect, reminderBody, type MockApi } from "./fixtures";

test.use({ timezoneId: "" });

const description = (page: Page) => page.getByRole("textbox", { name: "Meal description" });
const date = (page: Page) => page.locator("input[name=mealDate]");
const posts = (api: MockApi) => api.calls.filter(call => call.method === "POST" && call.path.endsWith("/split-reminders"));
const gets = (api: MockApi) => api.calls.filter(call => call.method === "GET" && call.path.endsWith("/split-reminders"));
async function enter(page: Page) { await description(page).press("Enter"); }
async function back(page: Page) {
  await page.getByRole("link", { name: "Back to friend" }).click();
  await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
}
async function open(page: Page) {
  await page.locator("[data-reminder-inbox]").click();
  await expect(description(page)).toBeVisible();
}
async function navigate(page: Page, path: string) {
  await page.evaluate(path => { history.pushState({}, "", path); dispatchEvent(new PopStateEvent("popstate")); }, path);
}

for (const width of [375, 1440]) {
  test(`received reminder dot persists until the last received removal at ${width}px`, async ({ page, servers, api }) => {
    await page.setViewportSize({ width, height: 900 });
    api.fail = 0;
    api.viewer = "friend";
    await page.goto(servers.absent + "friends/friendship/reminders");
    await description(page).fill("Supper");
    await enter(page);
    await expect(page.getByRole("form").getByRole("status")).toHaveText("Split reminder sent.");
    api.viewer = "me";
    await page.goto(servers.absent + "friends/friendship");
    const inbox = page.locator("[data-reminder-inbox]");
    const dot = inbox.locator('span[aria-hidden="true"]');
    await expect(inbox).toHaveAccessibleName("Reminders, 2 received open");
    await expect(dot).toHaveCount(1);
    await expect(dot).toBeVisible();
    await expect(dot).toBeEmpty();
    await expect(dot).toHaveClass(/bg-destructive/);
    await expect(dot).toHaveCSS("width", "8px");
    await expect(dot).toHaveCSS("height", "8px");
    await expect(inbox).not.toContainText(/\d/);
    await open(page);
    await back(page);
    await expect(inbox).toBeFocused();
    await expect(inbox).toHaveAccessibleName("Reminders, 2 received open");
    await expect(dot).toBeVisible();
    for (const [meal, remaining] of [["Dinner", 1], ["Supper", 0]] as const) {
      await open(page);
      const before = gets(api).length;
      const item = page.getByRole("listitem").filter({ hasText: meal });
      await item.getByRole("button", { name: "Mark as done" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Mark as done" }).click();
      await expect(item).toHaveCount(0);
      await expect.poll(() => gets(api).length).toBeGreaterThan(before);
      await back(page);
      await expect(inbox).toHaveAccessibleName(`Reminders, ${remaining} received open`);
      await expect(dot).toHaveCount(remaining);
      if (remaining) await expect(dot).toBeVisible();
      await expect(inbox).not.toContainText(/\d/);
    }
    await open(page);
    await expect(page.getByRole("listitem")).toHaveCount(1);
    await expect(page.getByRole("listitem")).toContainText("Lunch");
    await expect(page.getByRole("listitem")).toContainText("Sent by you");
    await back(page);
    await page.reload();
    await expect(inbox).toHaveAccessibleName("Reminders, 0 received open");
    await expect(dot).toHaveCount(0);
  });
}

test("the reminder button stays available without a dot while loading or failed and recovers on retry", async ({ page, servers }) => {
  let loading = true;
  let failed = true;
  let release = () => {};
  await page.route("**/api/v1/friendships/friendship/split-reminders", async route => {
    if (route.request().method() !== "GET") { await route.fallback(); return; }
    if (loading) await new Promise<void>(resolve => { release = resolve; });
    if (failed) { await route.fulfill({ status: 500, json: { detail: "Server error" } }); return; }
    await route.fallback();
  });
  await page.goto(servers.absent + "friends/friendship");
  const inbox = page.locator("[data-reminder-inbox]");
  const dot = inbox.locator('span[aria-hidden="true"]');
  await expect(inbox).toHaveAccessibleName("Reminders, count unavailable");
  await expect(dot).toHaveCount(0);
  await open(page);
  await expect(page.getByRole("status").filter({ hasText: "Loading reminders…" })).toBeVisible();
  loading = false;
  release();
  await expect(page.getByRole("button", { name: "Retry loading reminders" })).toBeVisible();
  await back(page);
  await expect(inbox).toHaveAccessibleName("Reminders, count unavailable");
  await expect(dot).toHaveCount(0);
  await open(page);
  const retry = page.getByRole("button", { name: "Retry loading reminders" });
  await expect(retry).toBeVisible();
  failed = false;
  await retry.click();
  await expect(page.getByRole("listitem").filter({ hasText: "Dinner" })).toBeVisible();
  await back(page);
  await expect(inbox).toHaveAccessibleName("Reminders, 1 received open");
  await expect(dot).toBeVisible();
});

test("registered meals require a local date and default to today", async ({ page, context, servers, api }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await page.clock.setFixedTime(new Date("2026-07-03T20:00:00Z"));
  await page.goto(servers.absent + "friends/friendship/reminders");
  await expect(date(page)).toHaveValue("2026-07-04");
  await description(page).fill("Supper");
  await date(page).fill("");
  await enter(page);
  await expect(date(page)).toBeFocused();
  expect(posts(api)).toHaveLength(0);
});

test("a nonexistent local meal date is rejected without sending and an ordinary date still saves", async ({ page, context, servers, api }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Pacific/Apia" });
  api.fail = 0;
  await page.goto(servers.absent + "friends/friendship/reminders");
  await description(page).fill("Island lunch");
  await date(page).fill("2011-12-30");
  await enter(page);
  await expect(page.locator("#split-error")).toHaveText("Choose a meal date that exists in your time zone.");
  expect(posts(api)).toHaveLength(0);
  await expect(date(page)).toHaveValue("2011-12-30");
  await expect(description(page)).toHaveValue("Island lunch");
  await date(page).fill("2011-12-31");
  await expect(page.locator("#split-error")).toBeEmpty();
  await enter(page);
  await expect(page.getByRole("status")).toContainText("Split reminder sent.");
  expect(reminderBody.parse(posts(api)[0].body).mealDate).toBe("2011-12-30T10:00:00.000Z");
});

test("keyboard send retains fields on errors, retries dates, guards duplicate sends and refreshes lists", async ({ page, context, servers, api }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await page.goto(servers.absent + "friends/friendship");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Test Friend");
  await expect(page.getByRole("button", { name: "Transfer Methods", exact: true })).toBeVisible();
  await open(page);
  await expect(page.getByRole("heading", { name: "Split reminders", exact: true })).toBeFocused();
  await expect.poll(() => gets(api).length).toBeGreaterThan(0);
  expect(gets(api).every(call => call.path === "/api/v1/friendships/friendship/split-reminders")).toBe(true);
  for (const method of ["GET", "POST"]) {
    expect(await page.evaluate(async method => (await fetch("http://cashus-api.invalid/api/v1/friendships/friend/split-reminders", { method, ...(method === "POST" ? { body: "{}" } : {}) })).status, method)).toBe(404);
  }
  api.calls.length = 0;
  expect(await page.locator('label[for="split-description"]').evaluate(label => label instanceof HTMLLabelElement && label.control?.getAttribute("name"))).toBe("description");
  expect(await page.locator('label[for="split-meal-date"]').evaluate(label => label instanceof HTMLLabelElement && label.control?.getAttribute("name"))).toBe("mealDate");
  await date(page).fill("2026-07-04");
  await description(page).fill("Lunch");
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(1);
  await expect(page.locator("fieldset")).toHaveJSProperty("disabled", false);
  await expect(description(page)).toHaveValue("Lunch");
  await expect(date(page)).toHaveValue("2026-07-04");
  await expect(page.getByRole("alert")).not.toBeEmpty();
  await expect(page.getByText("Could not send split reminder", { exact: true })).toBeVisible();
  expect(reminderBody.parse(posts(api)[0].body).mealDate).toBe("2026-07-03T15:00:00.000Z");
  expect(posts(api).every(request => !request.headers["idempotency-key"])).toBe(true);
  api.fail = 409;
  // Playwright has no timezone setter for a live context; change only this browser clock boundary.
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "America/Los_Angeles" });
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(2);
  await expect(page.locator("fieldset")).toHaveJSProperty("disabled", false);
  expect(reminderBody.parse(posts(api)[1].body).mealDate).toBe("2026-07-03T15:00:00.000Z");
  await expect(page.getByRole("alert")).toContainText("This meal already has an open reminder.");
  await description(page).fill("Lunch   ");
  await expect(page.getByRole("alert")).toBeEmpty();
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(3);
  await expect(page.locator("fieldset")).toHaveJSProperty("disabled", false);
  expect(reminderBody.parse(posts(api)[2].body).description).toBe("Lunch");
  await date(page).fill("2026-07-05");
  await expect(page.getByRole("alert")).toBeEmpty();
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(4);
  await expect(page.locator("fieldset")).toHaveJSProperty("disabled", false);
  expect(reminderBody.parse(posts(api)[3].body).mealDate).toBe("2026-07-05T07:00:00.000Z");
  await back(page);
  await expect(page.locator("[data-reminder-inbox]")).toBeFocused();
  await open(page);
  await expect(description(page)).toHaveValue("Lunch   ");
  await expect(date(page)).toHaveValue("2026-07-05");
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await description(page).fill("Dinner");
  api.hold = true; api.fail = 0;
  const before = gets(api).length;
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(5);
  await expect(page.locator("fieldset")).toHaveJSProperty("disabled", true);
  for (const control of await page.locator("fieldset input, fieldset button").all()) await expect(control).toBeDisabled();
  await page.locator("form").dispatchEvent("submit");
  expect(posts(api)).toHaveLength(5);
  api.release();
  await expect(description(page)).toHaveValue("");
  await expect(page.getByRole("form").getByRole("status")).toContainText("Split reminder sent.");
  await expect(page.locator("li").filter({ hasText: "Dinner" }).first()).toBeVisible();
  expect(posts(api).map(call => call.path)).toEqual(Array(5).fill("/api/v1/friendships/friendship/split-reminders"));
  await expect.poll(() => gets(api).length).toBeGreaterThan(before);
  expect(gets(api).every(call => call.path === "/api/v1/friendships/friendship/split-reminders")).toBe(true);
  await expect(page.locator("time").first()).toHaveAttribute("datetime", "2026-07-04T15:00:00.000Z");
  await expect(page.locator("time").first()).toHaveText("7/5/2026");
  expect(posts(api).every(request => !("idempotency-key" in request.headers))).toBe(true);
});

test("either friend can cancel or confirm with the keyboard and both see removal after reload", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.goto(servers.absent + "friends/friendship/reminders");
  const dinner = page.getByRole("listitem").filter({ hasText: "Dinner" });
  const lunch = page.getByRole("listitem").filter({ hasText: "Lunch" });
  await expect(dinner).toContainText("Sent by your friend · You paid");
  await expect(lunch).toContainText("Sent by you · Your friend paid");
  await expect(dinner.locator("time")).toHaveCount(0);
  const done = dinner.getByRole("button", { name: "Mark as done" });
  await done.press("Enter");
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toHaveAccessibleDescription("This removes the reminder for both of you. You can’t undo this.");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(done).toBeFocused();
  expect(api.calls.filter(call => call.method === "DELETE")).toEqual([]);
  await done.press("Enter");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(dinner).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Open reminders" })).toBeFocused();
  await back(page);
  await expect(page.locator("[data-reminder-inbox]")).toHaveAccessibleName("Reminders, 0 received open");
  await open(page);
  await lunch.getByRole("button", { name: "Mark as done" }).press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByText("No open reminders.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Open reminders" })).toBeFocused();
  expect(api.calls.filter(call => call.method === "DELETE").map(call => call.path)).toEqual(["/api/v1/split-reminders/a", "/api/v1/split-reminders/b"]);
  await page.reload();
  await expect(page.getByText("No open reminders.")).toBeVisible();
  api.viewer = "friend";
  await page.reload();
  await expect(page.getByText("No open reminders.")).toBeVisible();
});

test("a pending removal prevents repeats, a failure allows retry and a stale reminder is unavailable", async ({ page, servers, api }) => {
  api.hold = true;
  await page.goto(servers.absent + "friends/friendship/reminders");
  const dinner = page.getByRole("listitem").filter({ hasText: "Dinner" });
  const done = dinner.getByRole("button", { name: "Mark as done" });
  const confirm = page.getByRole("alertdialog").getByRole("button", { name: "Mark as done" });
  await done.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(done).toBeDisabled();
  await expect(done).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(confirm).toHaveCount(0);
  await expect.poll(() => api.calls.filter(call => call.method === "DELETE").length).toBe(1);
  api.hold = false;
  api.release();
  await expect(page.getByRole("alert").filter({ hasText: "Something went wrong" })).toBeVisible();
  await expect(done).toBeEnabled();
  await expect(done).toBeFocused();
  await expect(page.getByText("Could not remove reminder", { exact: true })).toBeVisible();
  api.fail = 404;
  await done.click();
  await confirm.click();
  await expect(page.getByRole("alert").filter({ hasText: "This reminder is no longer available." })).toBeVisible();
  await expect(page.getByText("Reminder unavailable", { exact: true })).toBeVisible();
  await expect(dinner).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Open reminders" })).toBeFocused();
});

test("reopening a cached reminder link waits offline and resumes fresh access before redirecting", async ({ page, context, servers, api }) => {
  const id = "11111111-1111-4111-8111-111111111111";
  const detailPath = "/split-reminders/" + id;
  await page.goto(servers.absent + "friends/friendship");
  await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
  await navigate(page, detailPath);
  await expect(page).toHaveURL(/\/friends\/friendship\/reminders$/);
  await expect(page.getByRole("listitem").filter({ hasText: "Dinner" })).toBeVisible();
  // Successful detail links replace their history entry with the inbox.
  await page.goBack();
  await expect(page).toHaveURL(/\/friends\/friendship$/);
  api.holdDetail = true;
  api.detailUnavailable = true;
  await context.setOffline(true);
  await expect.poll(() => page.evaluate(() => navigator.onLine)).toBe(false);
  await navigate(page, detailPath);
  await expect(page.getByRole("status")).toHaveText("Loading reminder…");
  await expect(page).toHaveURL(new RegExp(detailPath + "$"));
  await expect(description(page)).toHaveCount(0);
  await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
  expect(api.calls.filter(call => call.path.endsWith(id))).toHaveLength(1);
  await context.setOffline(false);
  await expect.poll(() => api.calls.filter(call => call.path.endsWith(id)).length).toBe(2);
  await expect(page.getByRole("status")).toHaveText("Loading reminder…");
  await expect(page).toHaveURL(new RegExp(detailPath + "$"));
  await expect(description(page)).toHaveCount(0);
  await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
  api.releaseDetail();
  await expect(page.getByRole("alert")).toHaveText("This reminder is no longer available.");
  await expect(page).toHaveURL(new RegExp(detailPath + "$"));
  expect(api.calls.filter(call => call.path.endsWith(id)).map(call => call.method)).toEqual(["GET", "GET"]);
});

test("direct links, browser Back, friend isolation and reload clearing retain the right draft", async ({ page, servers, api }) => {
  await page.goto(servers.absent + "friends/friendship/reminders");
  await expect(page).toHaveURL(/\/friends\/friendship\/reminders$/);
  await expect(page.getByRole("heading", { name: "Split reminders", exact: true })).toBeFocused();
  await description(page).fill("Production draft");
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(1);
  await expect(page.getByRole("alert")).not.toBeEmpty();
  await back(page);
  await expect(page.locator("[data-reminder-inbox]")).toBeFocused();
  await expect(page.locator("[data-reminder-inbox]")).toHaveAttribute("aria-label", /1 received open/);
  await open(page);
  await expect(description(page)).toHaveValue("Production draft");
  await page.goBack();
  await expect(page).toHaveURL(/\/friends\/friendship$/);
  await navigate(page, "/friends/second/reminders");
  await expect(description(page)).toHaveValue("");
  await description(page).fill("Second friend draft");
  await navigate(page, "/friends/friendship/reminders");
  await expect(description(page)).toHaveValue("Production draft");
  await page.reload();
  await expect(description(page)).toHaveValue("");
});

for (const replacement of ["newer", "same", "unchanged"] as const) {
  test(`an older send preserves a ${replacement} draft entry correctly`, async ({ page, servers, api }) => {
    api.fail = 0; api.hold = true;
    await page.clock.setFixedTime(new Date("2026-07-03T20:00:00Z"));
    await page.goto(servers.absent + "friends/friendship/reminders");
    const submitted = `Submitted ${replacement}`;
    const expected = replacement === "newer" ? "Newer draft" : replacement === "same" ? submitted : "";
    const expectedDate = replacement === "newer" ? "2026-07-07" : replacement === "same" ? "2026-07-06" : await date(page).inputValue();
    await description(page).fill(submitted);
    await date(page).fill("2026-07-06");
    const beforeSend = gets(api).length;
    await enter(page);
    await expect.poll(() => posts(api).length).toBe(1);
    await expect(page.locator("fieldset")).toHaveJSProperty("disabled", true);
    await back(page);
    await open(page);
    if (replacement !== "unchanged") {
      await description(page).fill("Temporary edit");
      await description(page).fill(expected);
      await date(page).fill(expectedDate);
    }
    api.release(); api.hold = false;
    await expect.poll(() => api.completed).toBe(1);
    await expect.poll(() => gets(api).length).toBeGreaterThan(beforeSend);
    await back(page);
    await open(page);
    await expect(description(page)).toHaveValue(expected);
    await expect(date(page)).toHaveValue(expectedDate);
  });
}

test("anonymous friends save privately before sharing and reload their list", async ({ page, context, servers, api }) => {
  api.fail = 0;
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await page.clock.setFixedTime(new Date("2026-07-03T20:00:00Z"));
  await page.goto(servers.absent + "friends/anonymous");
  await open(page);
  await expect(page.getByRole("heading", { name: "Split reminders", exact: true })).toBeFocused();
  await expect(date(page)).toHaveValue("2026-07-04");
  await expect(page.getByRole("button", { name: "Preview message" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Copy text" })).toHaveCount(0);
  await description(page).fill("  lunch   at Sora  ");
  await date(page).fill("");
  await enter(page);
  await expect(date(page)).toBeFocused();
  expect(posts(api)).toHaveLength(0);
  await date(page).fill("2026-07-04");
  await enter(page);
  await expect(page.getByRole("status")).toHaveText("Split reminder saved privately.");
  expect(reminderBody.parse(posts(api)[0].body)).toEqual({ description: "lunch at Sora", mealDate: "2026-07-03T15:00:00.000Z" });
  await page.reload();
  const saved = page.getByRole("listitem").filter({ hasText: "lunch at Sora" });
  await expect(saved).toContainText("Private · Only you can see this reminder");
  await expect(saved.locator("time")).toHaveText("7/4/2026");
  await expect(page.getByRole("button", { name: "Add bill" })).toHaveCount(0);
  await expect(saved.getByRole("button", { name: "Preview message" })).toBeVisible();
  await back(page);
  await expect(page.locator("[data-reminder-inbox]")).toBeFocused();
  await expect(page.getByRole("button", { name: "Transfer Methods", exact: true })).toHaveCount(0);
  expect(api.calls.filter(call => call.method !== "GET").map(call => call.path)).toEqual(["/api/v1/friendships/anonymous/split-reminders"]);
});

test("anonymous saved messages copy exactly the preview without identifiers or balances", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { configurable: true, value: undefined });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => { sessionStorage.setItem("copied-meal", text); },
    } });
  });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("  lunch   at Sora  ");
  await date(page).fill("2026-12-12");
  await enter(page);
  const saved = page.getByRole("listitem").filter({ hasText: "lunch at Sora" });
  await saved.getByRole("button", { name: "Preview message" }).click();
  const text = "Thanks for covering lunch at Sora on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.";
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("region", { name: "Message preview" })).toHaveText(text);
  await expect(dialog.getByText("Already asked? Check your chat first.", { exact: true })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Share message…", exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBeNull();
  const copy = dialog.getByRole("button", { name: "Copy text", exact: true });
  await copy.press("Enter");
  await expect(dialog.getByRole("status")).toHaveText("Text copied. Paste it into your chosen chat.");
  await expect(copy).toBeFocused();
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe(text);
  await page.keyboard.press("Escape");
  await expect(saved.getByRole("button", { name: "Preview message" })).toBeFocused();
  await page.reload();
  await expect(saved).toBeVisible();
  expect(api.calls.filter(call => call.method !== "GET").map(call => call.path)).toEqual(["/api/v1/friendships/anonymous/split-reminders"]);
});

test("multiple saved reminders reload newest first and preview only their own meal", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("First dinner");
  await date(page).fill("2026-12-12");
  await enter(page);
  await expect(page.getByRole("status")).toHaveText("Split reminder saved privately.");
  await description(page).fill("Second lunch");
  await date(page).fill("2026-12-13");
  await enter(page);
  await expect(page.locator("main").getByRole("listitem")).toHaveCount(2);
  await page.reload();
  const saved = page.locator("main").getByRole("listitem");
  await expect(saved.nth(0)).toContainText("Second lunch");
  await expect(saved.nth(1)).toContainText("First dinner");
  await saved.nth(0).getByRole("button", { name: "Preview message" }).click();
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveText("Thanks for covering Second lunch on 13 Dec! Can you record the meal and send me the breakdown? A reply here is fine.");
  await page.keyboard.press("Escape");
  await saved.nth(1).getByRole("button", { name: "Preview message" }).click();
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveText("Thanks for covering First dinner on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.");
  expect(posts(api)).toHaveLength(2);
});

test("a closed saved preview ignores an old clipboard result", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => {
        await new Promise<void>(resolve => window.addEventListener("finish-copy", () => resolve(), { once: true }));
        sessionStorage.setItem("copied-meal", text);
      },
    } });
  });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("first lunch");
  await date(page).fill("2026-12-12");
  await enter(page);
  const first = page.getByRole("listitem").filter({ hasText: "first lunch" });
  await first.getByRole("button", { name: "Preview message" }).click();
  await page.getByRole("button", { name: "Copy text", exact: true }).click();
  await page.keyboard.press("Escape");
  await first.getByRole("button", { name: "Preview message" }).click();
  await page.evaluate(() => window.dispatchEvent(new Event("finish-copy")));
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe("Thanks for covering first lunch on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.");
  await expect(page.getByRole("dialog").getByRole("status")).toBeEmpty();
});

test("saved-message sharing cancellation and failures preserve the record and allow retries", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { configurable: true, value: async (data: ShareData) => {
      sessionStorage.setItem("shared-meal", JSON.stringify(data));
      const failure = sessionStorage.getItem("share-failure");
      if (failure) throw new DOMException("Fixture share failure", failure);
    } });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => {
        if (sessionStorage.getItem("copy-failure")) throw new DOMException("Denied", "NotAllowedError");
        sessionStorage.setItem("copied-meal", text);
      },
    } });
    sessionStorage.setItem("share-failure", "AbortError");
    sessionStorage.setItem("copy-failure", "yes");
  });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("lunch at Sora");
  await date(page).fill("2026-12-12");
  await enter(page);
  const saved = page.getByRole("listitem").filter({ hasText: "lunch at Sora" });
  await saved.getByRole("button", { name: "Preview message" }).press("Enter");
  const text = "Thanks for covering lunch at Sora on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.";
  const dialog = page.getByRole("dialog");
  const preview = dialog.getByRole("region", { name: "Message preview" });
  await expect(preview).toHaveText(text);
  await expect(preview).toBeFocused();
  expect(await page.evaluate(() => sessionStorage.getItem("shared-meal"))).toBeNull();
  await page.keyboard.press("Tab");
  const share = dialog.getByRole("button", { name: "Share message…", exact: true });
  await expect(share).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("status")).toHaveText("Sharing cancelled or unavailable. Your saved reminder is ready to copy.");
  await expect(preview).toHaveText(text);
  expect(await page.evaluate(() => sessionStorage.getItem("shared-meal"))).toBe(JSON.stringify({ text }));
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBeNull();
  await page.evaluate(() => sessionStorage.setItem("share-failure", "NotAllowedError"));
  await share.click();
  await expect(dialog.getByRole("status")).toHaveText("Could not share message. Try again or use Copy text.");
  await page.evaluate(() => sessionStorage.removeItem("share-failure"));
  await share.click();
  await expect(dialog.getByRole("status")).toHaveText("Check your chat. Cashus cannot confirm delivery.");
  const copy = dialog.getByRole("button", { name: "Copy text", exact: true });
  await copy.click();
  await expect(dialog.getByRole("status")).toHaveText("Could not copy text. Try Copy text again.");
  await expect(copy).toBeFocused(); await expect(copy).toBeEnabled();
  await page.evaluate(() => sessionStorage.removeItem("copy-failure"));
  await page.keyboard.press("Enter");
  await expect(dialog.getByRole("status")).toHaveText("Text copied. Paste it into your chosen chat.");
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe(text);
  await page.keyboard.press("Escape");
  await page.reload();
  await expect(saved).toBeVisible();
  expect(api.calls.filter(call => call.method !== "GET")).toHaveLength(1);
});

test("anonymous validation and server errors preserve the draft; only saved meals can be previewed", async ({ page, context, servers, api }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await enter(page);
  await expect(description(page)).toBeFocused();
  for (const value of ["\u2003  ", "x".repeat(201), "🍜".repeat(201)]) {
    await description(page).fill(value);
    await enter(page);
    await expect(page.getByRole("alert")).toHaveText("Enter a description of 1–200 characters.");
    await expect(page.getByRole("button", { name: "Preview message", exact: true })).toHaveCount(0);
  }
  expect(posts(api)).toEqual([]);
  await description(page).fill("🍜".repeat(200));
  await date(page).fill("0001-01-01");
  await enter(page);
  await expect(page.getByRole("alert")).toHaveText("Choose a date within UTC years 0001–9999.");
  await date(page).fill("2026-12-12");
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(1);
  await expect(page.getByRole("alert")).not.toBeEmpty();
  await expect(description(page)).toHaveValue("🍜".repeat(200));
  await expect(page.getByText("Could not send split reminder", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Preview message", exact: true })).toHaveCount(0);
  api.fail = 409;
  await enter(page);
  await expect(page.getByRole("alert")).toHaveText("This meal already has an open reminder.");
  await expect(date(page)).toHaveValue("2026-12-12");
  await back(page);
  await open(page);
  await expect(description(page)).toHaveValue("🍜".repeat(200));
  await navigate(page, "/friends/friendship/reminders");
  await expect(description(page)).toHaveValue("");
  await navigate(page, "/friends/anonymous/reminders");
  await expect(description(page)).toHaveValue("🍜".repeat(200));
  api.fail = 0;
  await enter(page);
  await expect(page.locator("main").getByRole("listitem")).toContainText("🍜".repeat(200));
  await expect(description(page)).toHaveValue("");
});

test("private deletion needs keyboard confirmation; cancel and server failure preserve the saved record", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("Private dinner");
  await enter(page);
  const saved = page.getByRole("listitem").filter({ hasText: "Private dinner" });
  const done = saved.getByRole("button", { name: "Mark as done" });
  await done.press("Enter");
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toHaveAccessibleDescription("This permanently removes your private reminder. Only your list changes. You can’t undo this.");
  await expect(dialog.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(done).toBeFocused();
  expect(api.calls.filter(call => call.method === "DELETE")).toEqual([]);
  await page.reload();
  await expect(saved).toBeVisible();
  api.fail = 500;
  await done.click();
  await dialog.getByRole("button", { name: "Mark as done" }).click();
  await expect(page.getByText("Could not remove reminder", { exact: true })).toBeVisible();
  await page.reload();
  await expect(saved).toBeVisible();
  api.fail = 0;
  await done.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(saved).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Open reminders" })).toBeFocused();
  await page.reload();
  await expect(page.getByText("No open reminders.", { exact: true })).toBeVisible();
  expect(api.calls.filter(call => call.method !== "GET").map(call => call.path)).toEqual(["/api/v1/friendships/anonymous/split-reminders", "/api/v1/split-reminders/sent", "/api/v1/split-reminders/sent"]);
});

test("a stale private confirmation cannot delete a reminder after external linking", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("Private lunch");
  await enter(page);
  const saved = page.getByRole("listitem").filter({ hasText: "Private lunch" });
  await saved.getByRole("button", { name: "Mark as done" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toHaveAccessibleDescription("This permanently removes your private reminder. Only your list changes. You can’t undo this.");
  api.link();
  const response = page.waitForResponse(response => response.request().method() === "DELETE");
  await dialog.getByRole("button", { name: "Mark as done" }).click();
  expect((await response).status()).toBe(404);
  await expect(page.getByText("Friend not found", { exact: true })).toBeVisible();
  expect(api.calls.filter(call => call.method === "DELETE").map(call => call.search)).toEqual(["?friendshipId=anonymous"]);
  await navigate(page, "/friends/friendship/reminders");
  await expect(saved).toContainText("Sent by you · Your friend paid");
  await saved.getByRole("button", { name: "Mark as done" }).click();
  await expect(dialog).toHaveAccessibleDescription("This removes the reminder for both of you. You can’t undo this.");
  await dialog.getByRole("button", { name: "Mark as done" }).click();
  await expect(saved).toHaveCount(0);
  await page.reload();
  await expect(saved).toHaveCount(0);
  expect(api.calls.filter(call => call.method === "DELETE").map(call => call.search)).toEqual(["?friendshipId=anonymous", "?friendshipId=friendship"]);
});

test("registration keeps reminders private; manual linking warns, cancels, retries and opens the registered flow", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("Private lunch");
  await date(page).fill("2026-12-12");
  await enter(page);
  await expect(page.getByRole("listitem")).toContainText("Private lunch");
  api.registered = true;
  await page.reload();
  await expect(page.getByRole("listitem")).toContainText("Private · Only you can see this reminder");
  await back(page);
  await expect(page.getByText("Anonymous", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Link to Real Profile", exact: true }).click();
  await page.getByPlaceholder("Search by name or email...").fill("Test");
  const link = page.getByRole("dialog").getByRole("button", { name: "Link", exact: true });
  await link.click();
  const warning = page.getByRole("alertdialog");
  await expect(warning).toHaveAccessibleDescription("The linked friend will see all remaining split reminders. Both of you will be able to remove them.");
  await expect(warning.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(link).toBeFocused();
  expect(api.calls.filter(call => call.path === "/api/v1/profile/associate")).toEqual([]);
  api.associateFailure = true;
  await link.click();
  await warning.getByRole("button", { name: "Link profiles", exact: true }).click();
  await expect(page.getByText("Failed to link profile", { exact: true })).toBeVisible();
  expect(api.linked).toBe(false);
  await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).click();
  await open(page);
  await expect(page.locator("main").getByRole("listitem")).toContainText("Private · Only you can see this reminder");
  await back(page);
  await page.getByRole("button", { name: "Link to Real Profile", exact: true }).click();
  api.associateFailure = false;
  await page.getByPlaceholder("Search by name or email...").fill("Test");
  await page.getByRole("dialog").getByRole("button", { name: "Link", exact: true }).click();
  await warning.getByRole("button", { name: "Link profiles", exact: true }).click();
  await expect(page).toHaveURL(/\/friends$/);
  expect(api.linked).toBe(true);
  await navigate(page, "/friends/friendship/reminders");
  const transferred = page.getByRole("listitem").filter({ hasText: "Private lunch" });
  await expect(transferred).toContainText("Sent by you · Your friend paid");
  await expect(transferred.getByRole("button", { name: "Preview message" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Send split reminder", exact: true })).toBeVisible();
  await expect(description(page)).toHaveValue("");
  await description(page).fill("  PRIVATE   lunch  ");
  await date(page).fill("2026-12-12");
  const duplicate = page.waitForResponse(response => response.request().method() === "POST" && response.url().endsWith("/split-reminders"));
  await enter(page);
  expect((await duplicate).status()).toBe(409);
  await expect(page.locator("#split-error")).toHaveText("This meal already has an open reminder.");
  await description(page).fill("Explicit in-app lunch");
  await enter(page);
  await expect(page.getByRole("form").getByRole("status")).toContainText("Split reminder sent.");
  await expect(page.getByRole("listitem").filter({ hasText: "Explicit in-app lunch" })).toBeVisible();
  await expect(transferred).toBeVisible();
  expect(posts(api).map(call => call.path)).toEqual(["/api/v1/friendships/anonymous/split-reminders", "/api/v1/friendships/friendship/split-reminders", "/api/v1/friendships/friendship/split-reminders"]);
  expect(api.calls.filter(call => call.method !== "GET" && !call.path.includes("split-reminders")).map(call => call.path)).toEqual(["/api/v1/profile/associate", "/api/v1/profile/associate"]);
});

test("profile-link sharing warns about automatic linking before share or copy and stays separate from meal messages", async ({ page, servers, api }) => {
  api.fail = 0;
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { configurable: true, value: undefined });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => { sessionStorage.setItem("copied-profile", text); },
    } });
  });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("Private lunch");
  await enter(page);
  await expect(page.getByRole("listitem")).toContainText("Private lunch");
  await back(page);
  const share = page.getByRole("button", { name: "Share", exact: true });
  await share.click();
  const warning = page.getByRole("alertdialog");
  await expect(warning).toHaveAccessibleDescription("Opening this profile link can automatically link your friend’s account. The linked friend will see all remaining split reminders. Both of you will be able to remove them.");
  expect(await page.evaluate(() => sessionStorage.getItem("copied-profile"))).toBeNull();
  await expect(warning.getByRole("button", { name: "Cancel" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(share).toBeFocused();
  expect(await page.evaluate(() => sessionStorage.getItem("copied-profile"))).toBeNull();
  await share.click();
  await warning.getByRole("button", { name: "Share profile link", exact: true }).click();
  await expect(page.getByText("Copied to clipboard", { exact: true })).toBeVisible();
  const text = await page.evaluate(() => sessionStorage.getItem("copied-profile"));
  expect(text).toContain("Net balance:");
  expect(text).toContain("/f/test-friend");
  expect(text).not.toContain("Private lunch");
  await open(page);
  await expect(page.locator("main").getByRole("listitem")).toContainText("Private lunch");
  expect(api.linked).toBe(false);
  expect(api.calls.filter(call => call.method !== "GET")).toHaveLength(1);
});

test("drafts stay isolated by profile and friend and clear after success", async ({ page, servers }) => {
  await page.goto(servers.absent + "tests/__fixtures__/draft-isolation.html");
  await description(page).fill("Profile A draft");
  await page.getByRole("button", { name: "Switch profile" }).click();
  await expect(description(page)).toHaveValue("");
  await description(page).fill("Profile B draft");
  await page.getByRole("button", { name: "Switch friend" }).click();
  await expect(description(page)).toHaveValue("");
  await page.getByRole("button", { name: "Switch friend" }).click();
  await expect(description(page)).toHaveValue("Profile B draft");
  await page.getByRole("button", { name: "Switch profile" }).click();
  await expect(description(page)).toHaveValue("Profile A draft");
  await enter(page);
  await expect(page.getByRole("status")).toHaveText("Split reminder sent.");
  await page.getByRole("button", { name: "Switch profile" }).click();
  await page.getByRole("button", { name: "Switch profile" }).click();
  await expect(description(page)).toHaveValue("");
});

test("invalid descriptions do not send; valid trimmed descriptions can retry", async ({ page, servers, api }) => {
  await page.goto(servers.absent + "friends/friendship/reminders");
  for (const value of ["   ", "x".repeat(201)]) {
    await description(page).fill(value);
    await enter(page);
    await expect(page.getByRole("alert")).toHaveText("Enter a description of 1–200 characters.");
    expect(posts(api)).toHaveLength(0);
  }
  await description(page).fill("  Lunch   with friends  ");
  await enter(page);
  await expect.poll(() => posts(api).length).toBe(1);
  expect(reminderBody.parse(posts(api)[0].body)).toEqual({ description: "Lunch with friends", mealDate: expect.any(String) });
});
