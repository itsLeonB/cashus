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
  await expect(page.getByRole("status")).toContainText("Split reminder sent.");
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

test("anonymous friends can ask in chat but cannot open the inbox or transfer methods", async ({ page, servers, api }) => {
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await expect(page.getByRole("heading", { name: "Ask to split a meal", exact: true })).toBeVisible();
  await expect(page.locator("[data-reminder-inbox]")).toHaveCount(0);
  expect(api.calls.some(call => call.path.includes("/friendships/anonymous/split-reminders"))).toBe(false);
  await expect(page.getByRole("form", { name: "Send split reminder" })).toHaveCount(0);
  await navigate(page, "/friends/anonymous");
  await expect(page.getByText("Anonymous", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Transfer Methods", exact: true })).toHaveCount(0);
  const link = page.getByRole("button", { name: "Link to Real Profile", exact: true });
  const share = page.getByRole("button", { name: "Share", exact: true });
  await expect(link).toBeVisible(); await expect(share).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask to split a meal", exact: true })).toBeVisible();
  expect(await link.evaluate(element => {
    const share = [...document.querySelectorAll("button")].find(button => button.textContent?.trim() === "Share");
    const record = [...document.querySelectorAll("button")].find(button => button.textContent?.trim() === "Record Transaction");
    return element.parentElement === share?.parentElement && element.parentElement?.parentElement === record?.parentElement;
  })).toBe(true);
});

test("anonymous request previews normalized text and copies only that text without a date", async ({ page, servers, api }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "share", { configurable: true, value: undefined });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: {
      writeText: async (text: string) => { sessionStorage.setItem("copied-meal", text); },
    } });
  });
  await page.goto(servers.absent + "friends/anonymous");
  await page.getByRole("link", { name: "Ask to split a meal", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ask to split a meal", exact: true })).toBeFocused();
  await expect(page.getByText("Cashus cannot deliver an in-app reminder until you explicitly link the profiles.", { exact: true })).toBeVisible();
  await expect(page.getByRole("spinbutton")).toHaveCount(0);
  await description(page).fill("  lunch   at Sora  ");
  await enter(page);
  const text = "Thanks for covering lunch at Sora! Can you record the meal and send me the breakdown? A reply here is fine.";
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveText(text);
  await expect(page.getByText("Already asked? Check your chat first.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Share message…", exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBeNull();
  const copy = page.getByRole("button", { name: "Copy text", exact: true });
  await copy.focus(); await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toHaveText("Text copied. Paste it into your chosen chat.");
  await expect(copy).toBeFocused();
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe(text);
  await expect(description(page)).toHaveValue("  lunch   at Sora  ");
  expect(api.calls.filter(call => call.path.includes("split-reminders") || call.method !== "GET")).toEqual([]);
});

test("an old clipboard result does not report success for a new preview", async ({ page, servers }) => {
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
  await enter(page);
  await page.getByRole("button", { name: "Copy text", exact: true }).click();
  await description(page).fill("second lunch");
  await enter(page);
  await page.evaluate(() => window.dispatchEvent(new Event("finish-copy")));
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe("Thanks for covering first lunch! Can you record the meal and send me the breakdown? A reply here is fine.");
  await expect(page.getByRole("region", { name: "Message preview" })).toContainText("second lunch");
  await expect(page.getByRole("status")).toBeEmpty();
});

test("anonymous sharing keeps the dated preview on cancellation and failures and allows explicit retries", async ({ page, servers, api }) => {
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
  const text = "Thanks for covering lunch at Sora on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.";
  const preview = page.getByRole("region", { name: "Message preview" });
  await expect(preview).toHaveText(text);
  await expect(preview).toBeFocused();
  expect(await page.evaluate(() => sessionStorage.getItem("shared-meal"))).toBeNull();
  await page.keyboard.press("Tab");
  const share = page.getByRole("button", { name: "Share message…", exact: true });
  await expect(share).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toHaveText("Sharing cancelled or unavailable. Your draft is ready to copy.");
  await expect(description(page)).toHaveValue("lunch at Sora");
  await expect(date(page)).toHaveValue("2026-12-12");
  await expect(preview).toHaveText(text);
  expect(await page.evaluate(() => sessionStorage.getItem("shared-meal"))).toBe(JSON.stringify({ text }));
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBeNull();
  await page.evaluate(() => sessionStorage.setItem("share-failure", "NotAllowedError"));
  await share.click();
  await expect(page.getByRole("status")).toHaveText("Could not share message. Try again or use Copy text.");
  await page.evaluate(() => sessionStorage.removeItem("share-failure"));
  await share.click();
  await expect(page.getByRole("status")).toHaveText("Check your chat. Cashus cannot confirm delivery.");
  await expect(preview).toHaveText(text);
  const copy = page.getByRole("button", { name: "Copy text", exact: true });
  await copy.click();
  await expect(page.getByRole("status")).toHaveText("Could not copy text. Try Copy text again.");
  await expect(copy).toBeFocused(); await expect(copy).toBeEnabled();
  await page.evaluate(() => sessionStorage.removeItem("copy-failure"));
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toHaveText("Text copied. Paste it into your chosen chat.");
  expect(await page.evaluate(() => sessionStorage.getItem("copied-meal"))).toBe(text);
  expect(api.calls.filter(call => call.path.includes("split-reminders") || call.method !== "GET")).toEqual([]);
});

test("anonymous preview keeps a calendar date skipped by the local timezone", async ({ page, context, servers }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Pacific/Apia" });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("lunch");
  await date(page).fill("2011-12-30");
  await enter(page);
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveText("Thanks for covering lunch on 30 Dec! Can you record the meal and send me the breakdown? A reply here is fine.");
});

test("anonymous validation blocks invalid meals and Back retains a draft without sharing it", async ({ page, context, servers, api }) => {
  const clock = await context.newCDPSession(page);
  await clock.send("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await enter(page);
  await expect(description(page)).toBeFocused();
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveCount(0);
  for (const value of ["\u2003  ", "x".repeat(201), "🍜".repeat(201)]) {
    await description(page).fill(value);
    await enter(page);
    await expect(page.getByRole("alert")).toHaveText("Enter a description of 1–200 characters.");
    await expect(page.getByRole("button", { name: "Copy text", exact: true })).toHaveCount(0);
  }
  await description(page).fill("🍜".repeat(200));
  await enter(page);
  await expect(page.getByRole("region", { name: "Message preview" })).toBeVisible();
  await description(page).fill("\u2003lunch\u2003 at Sora\u2003");
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveCount(0);
  await date(page).fill("0001-01-01");
  await enter(page);
  await expect(page.getByRole("alert")).toHaveText("Choose a date within UTC years 0001–9999.");
  await date(page).fill("2026-12-12");
  await enter(page);
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveText("Thanks for covering lunch at Sora on 12 Dec! Can you record the meal and send me the breakdown? A reply here is fine.");
  await page.getByRole("link", { name: "Back to friend", exact: true }).click();
  const action = page.getByRole("link", { name: "Ask to split a meal", exact: true });
  await expect(action).toBeFocused();
  await action.press("Enter");
  await expect(description(page)).toHaveValue("\u2003lunch\u2003 at Sora\u2003");
  await expect(date(page)).toHaveValue("2026-12-12");
  await navigate(page, "/friends/friendship/reminders");
  await expect(description(page)).toHaveValue("");
  await navigate(page, "/friends/anonymous/reminders");
  await expect(description(page)).toHaveValue("\u2003lunch\u2003 at Sora\u2003");
  expect(api.calls.filter(call => call.method !== "GET" || call.path.includes("/anonymous/split-reminders"))).toEqual([]);
});

test("registration leaves the chat draft alone; explicit linking starts a blank in-app flow with duplicate checks", async ({ page, servers, api }) => {
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await description(page).fill("Unsent chat lunch");
  await date(page).fill("2026-12-12");
  await enter(page);
  api.registered = true;
  await page.getByRole("link", { name: "Back to friend", exact: true }).click();
  await expect(page.getByText("Anonymous", { exact: true })).toBeVisible();
  await expect(page.locator("[data-reminder-inbox]")).toHaveCount(0);
  await page.getByRole("link", { name: "Ask to split a meal", exact: true }).click();
  await expect(description(page)).toHaveValue("Unsent chat lunch");
  await expect(date(page)).toHaveValue("2026-12-12");
  await page.getByRole("link", { name: "Back to friend", exact: true }).click();
  await page.getByRole("button", { name: "Link to Real Profile", exact: true }).click();
  await page.getByPlaceholder("Search by name or email...").fill("Test");
  await expect(page.getByRole("dialog").getByText("Test Friend", { exact: true })).toBeVisible();
  expect(api.calls.filter(call => call.path.includes("split-reminders") || call.method !== "GET")).toEqual([]);
  await page.getByRole("dialog").getByRole("button", { name: "Link", exact: true }).click();
  await expect(page).toHaveURL(/\/friends$/);
  expect(api.linked).toBe(true);
  expect(api.calls.filter(call => call.method !== "GET").map(call => call.path)).toEqual(["/api/v1/profile/associate"]);
  for (const path of ["/api/v1/friendships/anonymous", "/api/v1/friendships/anonymous/split-reminders"]) {
    expect(await page.evaluate(async path => (await fetch(`http://cashus-api.invalid${path}`)).status, path)).toBe(404);
  }
  await navigate(page, "/friends/friendship");
  await expect(page.getByText("Anonymous", { exact: true })).toBeHidden();
  await expect(page.getByRole("link", { name: "Ask to split a meal", exact: true })).toHaveCount(0);
  await open(page);
  await expect(description(page)).toHaveValue("");
  await expect(date(page)).not.toHaveValue("");
  await expect(page.getByRole("region", { name: "Message preview" })).toHaveCount(0);
  expect(posts(api)).toEqual([]);
  api.fail = 409;
  await description(page).fill("Explicit in-app lunch");
  await enter(page);
  await expect(page.getByRole("alert")).toHaveText("This meal already has an open reminder.");
  expect(posts(api)).toHaveLength(1);
  expect(reminderBody.parse(posts(api)[0].body)).toEqual({ description: "Explicit in-app lunch", mealDate: expect.any(String) });
  expect(posts(api)[0].path).toBe("/api/v1/friendships/friendship/split-reminders");
  expect(api.calls.filter(call => call.method !== "GET").map(call => call.path)).toEqual(["/api/v1/profile/associate", "/api/v1/friendships/friendship/split-reminders"]);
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
