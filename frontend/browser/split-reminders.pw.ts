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
    await page.goto(servers.absent + "friends/friendship/reminders");
    const submitted = `Submitted ${replacement}`;
    const expected = replacement === "newer" ? "Newer draft" : replacement === "same" ? submitted : "";
    const expectedDate = replacement === "newer" ? "2026-07-07" : replacement === "same" ? "2026-07-06" : "";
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

test("anonymous friends cannot open reminders or transfer methods", async ({ page, servers, api }) => {
  await page.goto(servers.absent + "friends/anonymous/reminders");
  await expect(page.getByText("Reminders unavailable", { exact: true })).toBeVisible();
  expect(api.calls.some(call => call.path.includes("/friendships/anonymous/split-reminders"))).toBe(false);
  await expect(page.getByRole("form", { name: "Send split reminder" })).toHaveCount(0);
  await navigate(page, "/friends/anonymous");
  await expect(page.getByText("Anonymous", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Transfer Methods", exact: true })).toHaveCount(0);
  const link = page.getByRole("button", { name: "Link to Real Profile", exact: true });
  const share = page.getByRole("button", { name: "Share", exact: true });
  await expect(link).toBeVisible(); await expect(share).toBeVisible();
  expect(await link.evaluate(element => {
    const share = [...document.querySelectorAll("button")].find(button => button.textContent?.trim() === "Share");
    const record = [...document.querySelectorAll("button")].find(button => button.textContent?.trim() === "Record Transaction");
    return element.parentElement === share?.parentElement && element.parentElement?.parentElement === record?.parentElement;
  })).toBe(true);
});

test("drafts stay isolated by profile and friend and clear after success", async ({ page, servers }) => {
  await page.goto(servers.absent + "browser/__fixtures__/draft-isolation.html");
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
  expect(reminderBody.parse(posts(api)[0].body)).toEqual({ description: "Lunch with friends", mealDate: null });
});
