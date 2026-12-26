import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import type { Page } from "@playwright/test";
import type { SplitReminder } from "../src/lib/api/types";
import { test as base, expect } from "./fixtures";

const reminderId = "11111111-1111-4111-8111-111111111111";
const notificationId = "22222222-2222-4222-8222-222222222222";
const detailPath = `/split-reminders/${reminderId}`;
const inboxPath = "/friends/friendship/reminders";
const notification = {
  id: notificationId, type: "split-reminder-created", entityType: "split-reminder",
  entityId: reminderId, metadata: {}, title: "New split reminder", createdAt: "2026-12-26T00:00:00Z",
};
type Alerts = {
  notificationId: string;
  denyNotification: boolean;
  calls: { path: string; method: string }[];
  deletedBy: string[];
  unavailable: boolean;
  hold: boolean;
  release: () => void;
};
const test = base.extend<{ alerts: Alerts }>({
  alerts: [async ({ context, api }, use) => {
    const alerts: Alerts = { notificationId, denyNotification: false, calls: [], deletedBy: [], unavailable: false, hold: false, release: () => {} };
    const meal = { friendshipId: "friendship", mealDate: "2026-12-25T00:00:00Z", createdAt: "2026-12-26T00:00:00Z", updatedAt: "2026-12-26T00:00:00Z" };
    let reminders: SplitReminder[] = [
      { ...meal, id: reminderId, description: "Dinner", senderProfileId: "friend", recipientProfileId: "me" },
      { ...meal, id: "other", description: "Lunch", senderProfileId: "me", recipientProfileId: "friend" },
    ];
    let unread = true;
    await context.route("http://cashus-api.invalid/api/v1/**", async route => {
      const url = new URL(route.request().url());
      const path = url.pathname;
      const method = route.request().method();
      const isNotifications = path === "/api/v1/notifications" || path === `/api/v1/notifications/${encodeURIComponent(alerts.notificationId)}`;
      const isDetail = path === `/api/v1${detailPath}`;
      const isList = path === "/api/v1/friendships/friendship/split-reminders";
      if (!(isNotifications || isDetail || (isList && method === "GET"))) { await route.fallback(); return; }
      alerts.calls.push({ path, method });
      if (isNotifications && method === "GET" && path === "/api/v1/notifications") {
        await route.fulfill({ json: { data: unread && !alerts.denyNotification ? [{ ...notification, id: alerts.notificationId, readAt: null }] : [] } }); return;
      }
      if (isNotifications && method === "PATCH") {
        if (alerts.denyNotification) {
          await route.fulfill({ status: 404, json: { detail: "Notification not found" } }); return;
        }
        unread = false;
        await route.fulfill({ status: 204 }); return;
      }
      if (isList && method === "GET") {
        await route.fulfill({ json: { data: reminders } }); return;
      }
      if (isDetail && method === "DELETE") {
        expect(url.searchParams.get("friendshipId")).toBe("friendship");
        alerts.deletedBy.push(api.viewer);
        reminders = reminders.filter(reminder => reminder.id !== reminderId);
        await route.fulfill({ status: 204 }); return;
      }
      if (isDetail && method === "GET") {
        if (alerts.hold) await new Promise<void>(resolve => { alerts.release = resolve; });
        const reminder = reminders.find(reminder => reminder.id === reminderId);
        if (alerts.unavailable || !reminder) {
          await route.fulfill({ status: 404, json: { detail: "Reminder not found" } }); return;
        }
        await route.fulfill({ json: { data: reminder } }); return;
      }
      throw new Error(`Unexpected notification fixture request: ${method} ${path}`);
    });
    await use(alerts);
    expect(api.calls.filter(call => call.method !== "GET" && !(call.method === "POST" && call.path === "/api/v1/auth/login")), "Opening and reading alerts must not write reminders, bills or other data").toEqual([]);
  }, { auto: true }],
});

const dinner = (page: Page) => page.locator("main").getByRole("listitem").filter({ hasText: "Dinner" });
const detailReads = (alerts: Alerts) => alerts.calls.filter(call => call.path === `/api/v1${detailPath}` && call.method === "GET");
const writes = (alerts: Alerts) => alerts.calls.filter(call => call.method !== "GET");
async function navigate(page: Page, path: string) {
  await page.evaluate(path => { history.pushState({}, "", path); dispatchEvent(new PopStateEvent("popstate")); }, path);
}
async function openAlert(page: Page) {
  await page.getByRole("button", { name: "Notifications", exact: true }).click();
  await page.getByRole("button", { name: /New split reminder/ }).click();
}
async function expectUnavailable(page: Page) {
  await expect(page.getByRole("alert")).toHaveText("This reminder is no longer available.");
  await expect(page).toHaveURL(new RegExp(detailPath + "$"));
  await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Lunch", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "Meal description" })).toHaveCount(0);
}

test("in-app alert checks access, marks only the alert read, and keeps the matching meal after reload", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + "friends/friendship");
  await openAlert(page);
  await expect(page).toHaveURL(new RegExp(inboxPath + "$"));
  await expect(dinner(page)).toContainText("Sent by your friend · You paid");
  expect(detailReads(alerts)).toHaveLength(1);
  await page.reload();
  await expect(dinner(page)).toBeVisible();
  await expect(page.locator("main").getByRole("listitem")).toHaveCount(2);
  expect(writes(alerts)).toEqual([{ method: "PATCH", path: `/api/v1/notifications/${notificationId}` }]);
});

test("cold push URL opens the matching reminder through the existing notification handler", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + `friends?notification_id=${notificationId}&source=push`);
  await expect(page).toHaveURL(new RegExp(inboxPath + "$"));
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(1);
  expect(writes(alerts)).toEqual([{ method: "PATCH", path: `/api/v1/notifications/${notificationId}` }]);
});

test("service worker push click opens the matching reminder without changing it", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + "friends/friendship");
  await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
  await page.evaluate(id => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", {
    data: { type: "NOTIFICATION_CLICK", notificationId: id },
  })), notificationId);
  await expect(page).toHaveURL(new RegExp(inboxPath + "$"));
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(1);
  expect(writes(alerts)).toEqual([{ method: "PATCH", path: `/api/v1/notifications/${notificationId}` }]);
});

for (const warm of [false, true]) {
  test(`already-read push ${warm ? "message" : "URL"} still checks access and opens the meal`, async ({ page, servers, alerts }) => {
    await page.goto(servers.absent + "friends/friendship");
    await page.getByRole("button", { name: "Notifications", exact: true }).click();
    await page.getByRole("button", { name: "Mark all read", exact: true }).click();
    await expect(page.getByText("No new notifications", { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    if (warm) {
      await page.evaluate(({ notificationId, reminderId }) => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", {
        data: { type: "NOTIFICATION_CLICK", notificationId, reminderId },
      })), { notificationId, reminderId });
    } else {
      await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
    }
    await expect(page).toHaveURL(new RegExp(inboxPath + "$"));
    await expect(dinner(page)).toBeVisible();
    expect(detailReads(alerts)).toHaveLength(1);
    expect(writes(alerts)).toEqual([
      { method: "PATCH", path: "/api/v1/notifications" },
      { method: "PATCH", path: `/api/v1/notifications/${notificationId}` },
    ]);
    expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
  });
}

for (const reason of ["deleted", "outsider"] as const) {
  test(`already-read push hint rechecks access for ${reason} and shows no details`, async ({ page, servers, alerts }) => {
    await page.goto(servers.absent + "friends");
    await page.getByRole("button", { name: "Notifications", exact: true }).click();
    await page.getByRole("button", { name: "Mark all read", exact: true }).click();
    await expect(page.getByText("No new notifications", { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    alerts.unavailable = true;
    alerts.denyNotification = reason === "outsider";
    if (reason === "deleted") {
      await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
    } else {
      await page.evaluate(({ notificationId, reminderId }) => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", {
        data: { type: "NOTIFICATION_CLICK", notificationId, reminderId },
      })), { notificationId, reminderId });
    }
    await expectUnavailable(page);
    expect(detailReads(alerts)).toHaveLength(1);
    expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
  });
}

test.describe("push login return", () => {
  test.use({ authState: "anonymous" });
  test("warm push on login survives sign-in and checks reminder access", async ({ page, servers, alerts }) => {
    await page.goto(servers.absent + "login");
    const email = page.getByRole("textbox", { name: "Email", exact: true });
    await expect(email).toBeVisible();
    alerts.notificationId = "alert/one&source=evil";
    let click: (event: unknown) => void;
    const client = {
      url: page.url(), focus: async () => {},
      postMessage: (data: unknown) => page.evaluate(data => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data })), data),
    };
    runInNewContext(readFileSync("public/sw.js", "utf8"), {
      URL, URLSearchParams,
      self: {
        location: new URL(page.url()), clients: { matchAll: async () => [client] },
        addEventListener(type: string, handler: typeof click) { if (type === "notificationclick") click = handler; },
      },
    });
    await new Promise<void>((resolve, reject) => click({
      notification: { close() {}, data: { notification_id: alerts.notificationId, reminder_id: reminderId } },
      waitUntil: (promise: Promise<void>) => promise.then(resolve, reject),
    }));
    await expect.poll(() => page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toContain(reminderId);
    expect(detailReads(alerts)).toHaveLength(0);
    await email.fill("me@example.test");
    await page.getByLabel("Password", { exact: true }).fill("password");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(dinner(page)).toBeVisible();
    expect(detailReads(alerts)).toHaveLength(1);
    expect(writes(alerts)).toEqual([{ method: "PATCH", path: "/api/v1/notifications/alert%2Fone%26source%3Devil" }]);
  });
  test("cold hint survives login and opens only after fresh access validation", async ({ page, servers, alerts }) => {
    await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
    await expect(page).toHaveURL(/\/login$/);
    await page.getByRole("textbox", { name: "Email", exact: true }).fill("me@example.test");
    await page.getByLabel("Password", { exact: true }).fill("password");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(dinner(page)).toBeVisible();
    await expect(page).toHaveURL(new RegExp(inboxPath + "$"));
    expect(detailReads(alerts)).toHaveLength(1);
    expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
  });
});

test("a denied notification read does not prevent an independently authorized reminder GET", async ({ page, servers, alerts }) => {
  alerts.denyNotification = true;
  await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(1);
  expect(writes(alerts)).toEqual([{ method: "PATCH", path: `/api/v1/notifications/${notificationId}` }]);
  expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
});

test("repeated push on the same error page rechecks removal and recovery", async ({ page, servers, alerts }) => {
  alerts.unavailable = true;
  await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
  await expectUnavailable(page);
  const repeat = () => page.evaluate(data => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", { data })), {
    type: "NOTIFICATION_CLICK", notificationId, reminderId,
  });
  await repeat();
  await expect.poll(() => detailReads(alerts).length).toBe(2);
  await expectUnavailable(page);
  alerts.unavailable = false;
  await repeat();
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(3);
});

test("opening the same pending push again rechecks access after its first read", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + `friends?notification_id=${notificationId}&reminder_id=${reminderId}&source=push`);
  await expect(dinner(page)).toBeVisible();
  await navigate(page, "/friends");
  await expect(page).toHaveURL(/\/friends$/);
  await page.evaluate(({ notificationId, reminderId }) => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", {
    data: { type: "NOTIFICATION_CLICK", notificationId, reminderId },
  })), { notificationId, reminderId });
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(2);
});

test("push IDs stay scalar and cannot inject URL parameters or PATCH paths", async ({ page, servers, alerts }) => {
  alerts.notificationId = "alert/one?other=1&source=evil";
  await page.goto(servers.absent + "friends");
  await expect(page.getByRole("button", { name: "Notifications", exact: true })).toBeVisible();
  await page.evaluate(({ notificationId, reminderId }) => navigator.serviceWorker.dispatchEvent(new MessageEvent("message", {
    data: { type: "NOTIFICATION_CLICK", notificationId, reminderId },
  })), { notificationId: alerts.notificationId, reminderId });
  await expect(dinner(page)).toBeVisible();
  await expect.poll(() => writes(alerts)).toEqual([{ method: "PATCH", path: "/api/v1/notifications/alert%2Fone%3Fother%3D1%26source%3Devil" }]);
});

test("malformed persisted IDs cannot open a reminder", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + "friends");
  await expect(page.getByRole("button", { name: "Notifications", exact: true })).toBeVisible();
  await page.evaluate(({ notificationId, reminderId }) => sessionStorage.setItem("cashus_notification_context", JSON.stringify({ notification_id: [notificationId], reminder_id: reminderId, source: "push" })), { notificationId, reminderId });
  await page.reload();
  await expect(page.getByRole("button", { name: "Notifications", exact: true })).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
  await expect(page).toHaveURL(/\/friends$/);
  expect(detailReads(alerts)).toHaveLength(0);
});

test("unresolvable old ID-only push clears persisted intent and shows unavailable", async ({ page, servers }) => {
  await page.goto(servers.absent + "friends");
  await page.getByRole("button", { name: "Notifications", exact: true }).click();
  await page.getByRole("button", { name: "Mark all read", exact: true }).click();
  await expect(page.getByText("No new notifications", { exact: true })).toBeVisible();
  await page.evaluate(id => sessionStorage.setItem("cashus_notification_context", JSON.stringify({ notification_id: id, source: "push" })), notificationId);
  await page.reload();
  await expect(page.getByRole("alert")).toHaveText("This notification is no longer available.");
  expect(await page.evaluate(() => sessionStorage.getItem("cashus_notification_context"))).toBeNull();
  await expect(page).toHaveURL(/\/friends$/);
  await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
});

for (const destination of ["friend", "dropdown"]) {
  test(`missing notification alert clears on ${destination} navigation`, async ({ page, servers }) => {
    await page.goto(servers.absent + "friends?notification_id=missing&source=push");
    await expect(page).toHaveURL(/\/friends$/);
    const alert = page.getByText("This notification is no longer available.");
    await expect(alert).toBeVisible();
    if (destination === "dropdown") {
      await openAlert(page);
      await expect(dinner(page)).toBeVisible();
    } else {
      await navigate(page, "/friends/friendship");
      await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
    }
    await expect(alert).toHaveCount(0);
  });
}

test("mark all read leaves reminders unchanged and does not open them", async ({ page, servers, alerts }) => {
  await page.goto(servers.absent + "friends/friendship");
  await page.getByRole("button", { name: "Notifications", exact: true }).click();
  await page.getByRole("button", { name: "Mark all read", exact: true }).click();
  await expect(page.getByText("No new notifications", { exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/\/friends\/friendship$/);
  await page.locator("[data-reminder-inbox]").click();
  await expect(dinner(page)).toBeVisible();
  expect(detailReads(alerts)).toHaveLength(0);
  expect(writes(alerts)).toEqual([{ method: "PATCH", path: "/api/v1/notifications" }]);
});

for (const actor of ["me", "friend"] as const) {
  for (const source of ["in-app", "push"] as const) {
    test(`stale ${source} alert shows no meal details after ${actor === "me" ? "payer" : "sender"} deletes it`, async ({ page, servers, api, alerts }) => {
      api.viewer = actor;
      await page.goto(servers.absent + inboxPath.slice(1));
      await expect(dinner(page)).toContainText(actor === "me" ? "Sent by your friend · You paid" : "Sent by you · Your friend paid");
      await dinner(page).getByRole("button", { name: "Mark as done", exact: true }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Mark as done", exact: true }).click();
      await expect(dinner(page)).toHaveCount(0);
      expect(alerts.deletedBy).toEqual([actor]);
      api.viewer = "me";
      await page.goto(servers.absent + "friends/friendship" + (source === "push" ? `?notification_id=${notificationId}&source=push` : ""));
      if (source === "in-app") await openAlert(page);
      await expectUnavailable(page);
      expect(detailReads(alerts)).toHaveLength(1);
      expect(writes(alerts).map(call => call.method)).toEqual(["DELETE", "PATCH"]);
      await page.reload();
      await expectUnavailable(page);
    });
  }
}

for (const offline of [false, true]) {
  test(`cached reminder access is rechecked before alert navigation${offline ? " after reconnect" : ""}`, async ({ page, context, servers, alerts }) => {
    await page.goto(servers.absent + "friends/friendship");
    await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
    await navigate(page, detailPath);
    await expect(dinner(page)).toBeVisible();
    expect(detailReads(alerts)).toHaveLength(1);
    await page.getByRole("link", { name: "Back to friend", exact: true }).click();
    alerts.unavailable = true;
    alerts.hold = true;
    if (offline) await context.setOffline(true);
    await openAlert(page);
    await expect(page.getByRole("status")).toHaveText("Loading reminder…");
    await expect(page).toHaveURL(new RegExp(detailPath + "$"));
    await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
    if (offline) {
      expect(detailReads(alerts)).toHaveLength(1);
      await context.setOffline(false);
    }
    await expect.poll(() => detailReads(alerts).length).toBe(2);
    await expect(page.getByRole("status")).toHaveText("Loading reminder…");
    await expect(page.getByText("Dinner", { exact: true })).toHaveCount(0);
    alerts.release();
    await expectUnavailable(page);
    await expect.poll(() => writes(alerts)).toEqual([{ method: "PATCH", path: `/api/v1/notifications/${notificationId}` }]);
  });
}
