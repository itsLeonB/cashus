import { z } from "zod";
import { test as base, expect } from "./fixtures";
import type { GroupExpenseResponse } from "../src/lib/api/types";

const createBody = z.strictObject({ description: z.string().optional(), currency: z.string(), expenseDate: z.iso.date().optional() });
const updateBody = z.strictObject({ expenseDate: z.iso.date() });
type ExpenseApi = { expense: GroupExpenseResponse; fail: number; loseResponse?: boolean; failSync?: boolean; pendingSync?: Promise<void>; pending?: Promise<void>; calls: { method: string; body: unknown }[] };
const test = base.extend<{ expenses: ExpenseApi }>({
  expenses: [async ({ context, api: _api }, use) => {
    const profile = { id: "me", name: "Me", avatar: "", isUser: true };
    const state: ExpenseApi = {
      expense: {
        id: "expense", description: "Dinner", currency: "IDR", expenseDate: "2026-07-02",
        status: "DRAFT", creator: profile, payer: profile, billExists: false,
        bill: { id: "", imageUrl: "", status: "NOT_DETECTED", createdAt: "2026-07-04T00:30:00Z", updatedAt: "2026-07-04T00:30:00Z" },
        confirmationPreview: { id: "expense", description: "Dinner", currency: "IDR", participants: [], payer: profile, totalAmount: "0" },
        isPreviewable: false, items: [], participants: [], otherFees: [],
        totalAmount: "0", feesTotalAmount: "0", itemsTotalAmount: "0",
        createdAt: "2026-07-04T00:30:00Z", updatedAt: "2026-07-04T01:00:00Z",
      }, fail: 0, calls: [],
    };
    await context.route("http://cashus-api.invalid/api/v1/friendships", async route => {
      if (route.request().method() !== "GET") return route.fallback();
      await route.fulfill({ json: { data: [
        { id: "friendship", profileId: "friend", profileName: "Test Friend", type: "REAL" },
      ] } });
    });
    let deleted = false;
    await context.route("http://cashus-api.invalid/api/v1/group-expenses**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();
      const json = (data: unknown, status = 200) => route.fulfill({ status, json: { data } });
      if (method === "GET") {
        if (url.pathname === "/api/v1/group-expenses/fee-calculation-methods") { await json([]); return; }
        if (url.pathname === "/api/v1/group-expenses/expense") {
          if (deleted) await route.fulfill({ status: 404, json: { detail: "Not found" } });
          else await json(state.expense);
          return;
        }
        if (url.pathname === "/api/v1/group-expenses/recent") { await json([state.expense]); return; }
        if (url.pathname === "/api/v1/group-expenses") {
          const status = url.searchParams.get("status");
          const ownership = url.searchParams.get("ownership");
          await json(!deleted && (status === state.expense.status || status === "UNCONFIRMED" && state.expense.status !== "CONFIRMED") &&
            (ownership === "OWNED" ? state.expense.creator.isUser : !state.expense.creator.isUser) ? [state.expense] : []); return;
        }
      }
      const body: unknown = request.postData() ? JSON.parse(request.postData() ?? "null") : null;
      if (method === "POST" && url.pathname === "/api/v1/group-expenses") {
        const data = createBody.parse(body);
        state.calls.push({ method, body });
        await state.pending;
        if (state.fail) {
          await route.fulfill({ status: state.fail, json: { detail: "Expense could not be created" } }); return;
        }
        state.expense = { ...state.expense, ...data, expenseDate: data.expenseDate ?? state.expense.createdAt.slice(0, 10) };
        if (state.loseResponse) return route.abort("connectionreset");
        await json(state.expense, 201); return;
      }
      if (method === "PUT" && url.pathname === "/api/v1/group-expenses/expense/expense-date") {
        const data = updateBody.parse(body);
        state.calls.push({ method, body });
        await state.pending;
        if (state.fail) {
          await route.fulfill({ status: state.fail, json: { detail: "Expense date could not be saved" } }); return;
        }
        state.expense = { ...state.expense, ...data };
        await route.fulfill({ status: 204 }); return;
      }
      if (method === "DELETE" && url.pathname === "/api/v1/group-expenses/expense") {
        state.calls.push({ method, body });
        deleted = true;
        await route.fulfill({ status: 204 }); return;
      }
      if (method === "PUT" && url.pathname === "/api/v1/group-expenses/expense/participants") {
        const data = z.strictObject({ participantProfileIds: z.array(z.string()), payerProfileId: z.string(), proxyByProfileIds: z.strictObject({}) }).parse(body);
        state.calls.push({ method, body });
        await state.pendingSync;
        if (state.failSync) {
          await route.fulfill({ status: 422, json: { detail: "Invalid participants" } }); return;
        }
        const profiles = [profile, { id: "friend", name: "Test Friend", avatar: "", isUser: false }];
        const selected = profiles.filter(person => person.id === profile.id || data.participantProfileIds.includes(person.id));
        const payer = selected.find(person => person.id === data.payerProfileId);
        if (!payer) throw new Error("Missing payer");
        state.expense.payer = payer;
        state.expense.participants = selected.map(participantProfile => ({ participantProfile, shareAmount: "0", hasProxy: false }));
        await route.fulfill({ status: 204 }); return;
      }
      if (method === "POST" && url.pathname === "/api/v1/group-expenses/expense/items") {
        const item = z.strictObject({ name: z.string(), amount: z.string(), quantity: z.number() }).parse(body);
        state.calls.push({ method, body });
        const { createdAt, updatedAt, id } = state.expense;
        state.expense.items = [{ ...item, id: "item", groupExpenseId: id, createdAt, updatedAt }];
        state.expense.totalAmount = state.expense.itemsTotalAmount = item.amount;
        await route.fulfill({ status: 204 }); return;
      }
      // The shared fixture rejects unknown requests.
      await route.fallback();
    });
    await use(state);
  }, { auto: true }],
});

test.use({ timezoneId: "America/Los_Angeles" });

test("only the recipient can start a bill, and a stale reminder cannot prefill it", async ({ page, servers, expenses }) => {
  await page.goto(servers.absent + "friends/friendship/reminders");
  const add = page.getByRole("button", { name: "Add bill" });
  await expect(page.getByRole("listitem").filter({ hasText: "Dinner" }).getByRole("button", { name: "Add bill" })).toBeVisible();
  await expect(add).toHaveCount(1);
  await page.clock.setFixedTime(new Date("2026-07-04T00:30:00Z"));
  await add.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Description (optional)")).toHaveValue("Dinner");
  await expect(dialog.getByLabel("Expense date")).toHaveText("July 4, 2026");
  await page.keyboard.press("Escape");
  await expect(add).toBeFocused();
  await page.route("**/friendships/friendship/split-reminders", route => route.fulfill({ json: { data: [] } }));
  await add.click();
  await expect(page.getByText("No open reminders.")).toBeVisible();
  await expect(dialog).toHaveCount(0);
  expect(expenses.calls).toEqual([]);
});

test("a received-looking row for another profile has no shortcut", async ({ page, servers }) => {
  await page.route("**/friendships/friendship/split-reminders", route => route.fulfill({ json: { data: [{
    id: "other", friendshipId: "friendship", senderProfileId: "friend", recipientProfileId: "unrelated",
    description: "Other meal", mealDate: null, createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
  }] } }));
  await page.goto(servers.absent + "friends/friendship/reminders");
  await expect(page.getByText("Other meal")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add bill" })).toHaveCount(0);
});

test("a failed access recheck cannot open the cached meal", async ({ page, servers, expenses }) => {
  await page.goto(servers.absent + "friends/friendship/reminders");
  const add = page.getByRole("button", { name: "Add bill" });
  await expect(add).toBeVisible();
  await page.route("**/friendships/friendship/split-reminders", route => route.fulfill({ status: 404, json: { detail: "Not found" } }));
  await add.click();
  await expect(page.getByRole("button", { name: "Retry loading reminders" })).toBeVisible();
  await expect(add).toHaveCount(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(expenses.calls).toEqual([]);
});

test("undated meals omit the expense date and allow a failed create to retry", async ({ page, servers, expenses }) => {
  await page.goto(servers.absent + "friends/friendship/reminders");
  await page.getByRole("button", { name: "Add bill" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
  await dialog.getByRole("button", { name: /Test Friend/ }).click();
  await expect(dialog.getByText("1 participant selected • Payer: Me")).toBeVisible();
  expenses.fail = 422;
  const create = dialog.getByRole("button", { name: "Create expense" });
  await create.click();
  await expect(page.getByRole("status").filter({ hasText: "Failed to create expense" })).toBeVisible();
  expenses.fail = 0;
  await create.click();
  await expect(page.getByRole("heading", { name: "Dinner" })).toBeVisible();
  expect(expenses.calls).toEqual([
    { method: "POST", body: { description: "Dinner", currency: "IDR" } },
    { method: "POST", body: { description: "Dinner", currency: "IDR" } },
    { method: "PUT", body: { participantProfileIds: ["me"], payerProfileId: "me", proxyByProfileIds: {} } },
  ]);
});

test.describe("bills from split reminders", () => {
  test.use({ timezoneId: "Pacific/Kiritimati" });
  test.beforeEach(async ({ page, servers, api }) => {
    api.viewer = "friend";
    api.fail = 0;
    await page.goto(servers.absent + "friends/friendship/reminders");
    await page.getByLabel("Meal description").fill("Supper");
    await page.getByLabel("Meal date").fill("2026-07-02");
    await page.getByRole("button", { name: "Send split reminder" }).click();
    const meal = page.getByRole("listitem").filter({ hasText: "Supper" });
    await expect(meal).toBeVisible();
    await expect(meal.getByRole("button", { name: "Add bill" })).toHaveCount(0);
    api.viewer = "me";
    await page.goto(servers.absent + "friends/friendship");
    await page.getByRole("link", { name: /Reminders,/ }).click();
    await page.clock.setFixedTime(new Date("2026-07-04T00:30:00Z"));
    await meal.getByRole("button", { name: "Add bill" }).click();
  });

  test("a local meal day ahead of UTC must be corrected on Details", async ({ page, expenses }) => {
    await page.clock.setFixedTime(new Date("2026-07-01T12:00:00Z"));
    const dialog = page.getByRole("dialog");
    const next = dialog.getByRole("button", { name: "Next: Add Participants" });
    await next.click();
    await expect(dialog.getByRole("alert")).toContainText("2026-07-01 (UTC)");
    const date = dialog.getByLabel("Expense date");
    await expect(date).toHaveText("July 2, 2026");
    await date.click();
    await page.getByRole("button", { name: /July 1st, 2026/ }).click();
    await expect(dialog.getByRole("alert")).toHaveCount(0);
    await next.click();
    await dialog.getByRole("button", { name: "Create expense" }).click();
    await expect(page.getByRole("heading", { name: "Supper" })).toBeVisible();
    expect(expenses.expense.expenseDate).toBe("2026-07-01");
  });

  test("edits survive when the sender removes the reminder during entry", async ({ page, context, servers, api }) => {
    const dialog = page.getByRole("dialog");
    const description = dialog.getByLabel("Description (optional)");
    await description.fill("Edited supper");
    api.viewer = "friend";
    const sender = await context.newPage();
    await sender.goto(servers.absent + "friends/friendship/reminders");
    const meal = sender.getByRole("listitem").filter({ hasText: "Supper" });
    await meal.getByRole("button", { name: "Mark as done" }).click();
    await sender.getByRole("alertdialog").getByRole("button", { name: "Mark as done" }).click();
    await expect(meal).toHaveCount(0);
    api.viewer = "me";
    await sender.close();
    await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByText("Supper", { exact: true })).toHaveCount(0);
    await expect(description).toHaveValue("Edited supper");
    await dialog.getByRole("button", { name: "Close" }).click();
    await expect(page.getByRole("heading", { name: "Open reminders" })).toBeFocused();
  });

  for (const method of ["POST", "PUT"]) {
    test(`Back during ${method} lets the save finish without leaving the friend page`, async ({ page, expenses, servers }) => {
      const dialog = page.getByRole("dialog");
      await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
      let release = () => {};
      const pending = new Promise<void>(resolve => { release = resolve; });
      if (method === "POST") expenses.pending = pending;
      else expenses.pendingSync = pending;
      const saved = page.waitForResponse(response => response.url().endsWith("/expense/participants"));
      try {
        await dialog.getByRole("button", { name: "Create expense" }).click();
        await expect.poll(() => expenses.calls.at(-1)?.method).toBe(method);
        await page.goBack();
        await expect(dialog).toHaveCount(0);
      } finally { release(); }
      await (await saved).finished();
      await expect(page.getByRole("link", { name: /Reminders,/ })).toBeFocused({ timeout: 2000 });
      await expect(page).toHaveURL(servers.absent + "friends/friendship", { timeout: 1500 });
      expect(expenses.calls.map(call => call.method)).toEqual(["POST", "PUT"]);
    });
  }

  for (const method of ["POST", "PUT"]) {
    test(`offline before ${method} does not queue a write on reconnect`, async ({ page, context, expenses }) => {
      const dialog = page.getByRole("dialog");
      await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
      let release = () => {};
      if (method === "PUT") expenses.pending = new Promise<void>(resolve => { release = resolve; });
      else await context.setOffline(true);
      try {
        await dialog.getByRole("button", { name: "Create expense" }).click();
        if (method === "PUT") {
          await expect.poll(() => expenses.calls.length).toBe(1);
          await context.setOffline(true);
        }
      } finally { release(); }
      await expect(dialog.getByRole("alert")).toContainText(/offline/i, { timeout: 2500 });
      if (method === "POST") {
        await page.keyboard.press("Escape");
        await expect(dialog).toHaveCount(0);
      }
      const refreshed = page.waitForResponse(response => response.url().endsWith("/friendship/split-reminders"));
      await context.setOffline(false);
      await refreshed;
      if (method === "POST") {
        expect(expenses.calls).toEqual([]);
        await page.getByRole("listitem").filter({ hasText: "Supper" }).getByRole("button", { name: "Add bill" }).click();
        await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
        await dialog.getByRole("button", { name: "Create expense" }).click();
      } else {
        expect(expenses.calls.map(call => call.method)).toEqual(["POST"]);
        await dialog.getByRole("button", { name: "Save participants" }).click();
      }
      await expect(page.getByRole("heading", { name: "Supper" })).toBeVisible();
      expect(expenses.calls.map(call => call.method)).toEqual(["POST", "PUT"]);
    });
  }

  test("a lost create response directs the payer to Drafts instead of creating twice", async ({ page, expenses }) => {
    expenses.loseResponse = true;
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
    const create = dialog.getByRole("button", { name: "Create expense" });
    await create.click();
    await expect(dialog.getByRole("alert")).toContainText("Check Drafts", { timeout: 2500 });
    expect(expenses.expense.description).toBe("Supper");
    await expect(create).toBeDisabled();
    await expect(dialog.getByRole("button", { name: "Back" })).toHaveCount(0);
    await page.keyboard.press("Enter");
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    expect(expenses.calls.map(call => call.method)).toEqual(["POST"]);
  });

  for (const actor of ["me", "friend"] as const) {
    test(`saving keeps the reminder and removal by ${actor} keeps the bill`, async ({ page, servers, expenses, api }) => {
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Description (optional)").fill("Shared supper");
      await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
      await dialog.getByRole("button", { name: "Create expense" }).click();
      await expect(page.getByRole("heading", { name: "Shared supper" })).toBeVisible();
      await page.getByRole("button", { name: "Add Item", exact: true }).click();
      await expect(dialog.getByLabel("Amount (IDR)")).toHaveValue("");
      await dialog.getByLabel("Item Name").fill("Soup");
      await dialog.getByLabel("Amount (IDR)").fill("20000");
      await dialog.getByRole("button", { name: "Add Item" }).click();
      await expect(page.getByText("Soup", { exact: true })).toBeVisible();
      await page.reload();
      await expect(page.locator("time").first()).toHaveAttribute("datetime", "2026-07-02");
      await expect(page.getByText("2 participants", { exact: true })).toBeVisible();
      await expect(page.getByText("You", { exact: true }).first()).toBeVisible();
      api.viewer = actor;
      await page.goto(servers.absent + "friends/friendship/reminders");
      const meal = page.getByRole("listitem").filter({ hasText: "Supper" });
      await meal.getByRole("button", { name: "Mark as done" }).click();
      await page.getByRole("alertdialog").getByRole("button", { name: "Mark as done" }).click();
      await expect(meal).toHaveCount(0);
      api.viewer = "me";
      await page.reload();
      await expect(page.getByText("Dinner", { exact: true })).toBeVisible();
      await expect(meal).toHaveCount(0);
      await page.getByRole("link", { name: "Back to friend" }).click();
      await expect(page.getByText(/1,000,000\.00/).first()).toBeVisible();
      await page.goto(servers.absent + "expenses/expense");
      await expect(page.getByRole("heading", { name: "Shared supper" })).toBeVisible();
      await expect(page.getByText("Soup", { exact: true })).toBeVisible();
      await expect(page.locator("time").first()).toHaveAttribute("datetime", "2026-07-02");
      await expect(page.getByText("2 participants", { exact: true })).toBeVisible();
      expect(expenses.calls).toEqual([
        { method: "POST", body: { description: "Shared supper", currency: "IDR", expenseDate: "2026-07-02" } },
        { method: "PUT", body: { participantProfileIds: ["me", "friend"], payerProfileId: "me", proxyByProfileIds: {} } },
        { method: "POST", body: { name: "Soup", amount: "20000", quantity: 1 } },
      ]);
    });
  }

  test("upload starts only after creation; editing and deleting the draft leave the meal", async ({ page, servers, expenses }) => {
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Upload Bill", exact: true }).click();
    await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
    await dialog.getByRole("button", { name: "Create expense" }).click();
    await dialog.getByRole("button", { name: "Skip" }).click();
    await page.getByRole("button", { name: "Edit expense date" }).click();
    await dialog.getByLabel("Expense date").click();
    await page.getByRole("button", { name: /July 1st, 2026/ }).click();
    await dialog.getByRole("button", { name: "Save date" }).click();
    await expect(page.locator("time").first()).toHaveAttribute("datetime", "2026-07-01");
    await page.getByRole("button", { name: "Delete Expense" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Delete", exact: true }).click();
    await expect(page).toHaveURL(servers.absent + "expenses");
    expect(expenses.calls.map(call => call.method)).toEqual(["POST", "PUT", "PUT", "DELETE"]);
    await page.goto(servers.absent + "friends/friendship/reminders");
    const meal = page.getByRole("listitem").filter({ hasText: "Supper" });
    await expect(meal.locator("time")).toHaveText("7/2/2026");
    await expect(meal.getByRole("button", { name: "Add bill" })).toBeVisible();
  });

  test("friendship refresh errors preserve edits and the participant retry without another draft", async ({ page, expenses }) => {
    const dialog = page.getByRole("dialog");
    const description = dialog.getByLabel("Description (optional)");
    await description.fill("Edited supper");
    const next = dialog.getByRole("button", { name: "Next: Add Participants" });
    await next.click();
    await dialog.getByRole("button", { name: /Test Friend/ }).click();
    const friendship = "**/friendships/friendship";
    const refresh = () => page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
    await page.clock.setFixedTime(new Date(Date.now() + 600_000));
    await page.route(friendship, route => route.fulfill({ status: 503, json: {} }));
    await refresh();
    const error = page.getByText("Could not load friendship.");
    await expect(error).toBeVisible();
    await expect(page.getByRole("button", { name: /Add bill|Send split reminder|Mark as done/, includeHidden: true })).toHaveCount(0);
    await expect(dialog.getByText("1 participant selected • Payer: Me")).toBeVisible();
    await dialog.getByRole("button", { name: "Back" }).click();
    await expect(description).toHaveValue("Edited supper");
    await page.unroute(friendship);
    await refresh();
    await expect(error).toHaveCount(0);
    await next.click();
    expenses.failSync = true;
    await dialog.getByRole("button", { name: "Create expense" }).click();
    await expect(page.getByText("Failed to update participants")).toBeVisible();
    await page.clock.setFixedTime(new Date(Date.now() + 1_200_000));
    await page.route(friendship, route => route.fulfill({ status: 503, json: {} }));
    await refresh();
    await expect(error).toBeVisible();
    await page.unroute(friendship);
    await refresh();
    await expect(error).toHaveCount(0);
    expenses.failSync = false;
    await dialog.getByRole("button", { name: "Save participants" }).click();
    await expect(page.getByRole("heading", { name: "Edited supper" })).toBeVisible();
    expect(expenses.calls.map(call => call.method)).toEqual(["POST", "PUT", "PUT"]);
  });

  test("a participant retry after creation never posts another draft", async ({ page, expenses }) => {
    const dialog = page.getByRole("dialog");
    await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
    await dialog.getByText("Set as Payer").click();
    expenses.failSync = true;
    let release = () => {};
    expenses.pending = new Promise<void>(resolve => { release = resolve; });
    const create = dialog.getByRole("button", { name: "Create expense" });
    try {
      await create.click();
      await expect(create).toBeDisabled();
      await expect(dialog.getByRole("button", { name: "Back" })).toBeDisabled();
      await page.keyboard.press("Escape");
      await expect(dialog).toBeVisible();
    } finally { release(); }
    await expect(page.getByRole("status").filter({ hasText: "Failed to update participants" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Back" })).toHaveCount(0);
    await page.route("**/friendships/friendship/split-reminders", route => route.fulfill({ status: 500, json: {} }));
    await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByText("Retry loading reminders")).toBeVisible();
    expenses.failSync = false;
    await dialog.getByRole("button", { name: "Save participants" }).click();
    await expect(page.getByRole("heading", { name: "Supper" })).toBeVisible();
    await expect(page.getByText("Test Friend", { exact: true })).toBeVisible();
    expect(expenses.calls.map(call => call.method)).toEqual(["POST", "PUT", "PUT"]);
  });

  test("recipient can edit, validate, go back and abandon without a draft", async ({ page, expenses }) => {
    const dialog = page.getByRole("dialog");
    const description = dialog.getByLabel("Description (optional)");
    const date = dialog.getByLabel("Expense date");
    await expect(description).toHaveValue("Supper");
    await expect(date).toHaveText("July 2, 2026");
    await description.fill("Changed");
    await date.click();
    await page.getByRole("button", { name: /July 1st, 2026/ }).click();
    const next = dialog.getByRole("button", { name: "Next: Add Participants" });
    await next.click();
    expect(expenses.calls).toEqual([]);
    await expect(dialog.getByText("2 participants selected • Payer: Me")).toBeVisible();
    await dialog.getByRole("button", { name: /Me.*You/ }).click();
    await expect(dialog.getByRole("button", { name: "Create expense" })).toBeDisabled();
    await dialog.getByRole("button", { name: /Test Friend/ }).getByText("Set as Payer").click();
    await dialog.getByRole("button", { name: "Back" }).click();
    await expect(description).toHaveValue("Changed");
    await expect(date).toHaveText("July 1, 2026");
    await next.click();
    await expect(dialog.getByText("1 participant selected • Payer: Test Friend")).toBeVisible();
    await dialog.getByRole("button", { name: "Close" }).click();
    await page.getByRole("listitem").filter({ hasText: "Supper" }).getByRole("button", { name: "Add bill" }).click();
    await expect(description).toHaveValue("Supper");
    await dialog.getByRole("button", { name: "Upload Bill", exact: true }).click();
    await next.click();
    await page.goBack();
    await expect(dialog).toHaveCount(0);
    expect(expenses.calls).toEqual([]);
  });
});


test("creator can edit a READY expense date, retry errors and refresh cached detail, list and recent", async ({ page, servers, expenses }) => {
  expenses.expense.status = "READY";
  await page.goto(`${servers.absent}dashboard`);
  await page.getByRole("link").filter({ hasText: "Dinner" }).click();
  await expect(page.getByRole("button", { name: "Edit expense date", exact: true })).toBeVisible();
  // Load TZDate before Playwright replaces Date, preserving the widget's timezone semantics.
  await page.clock.setFixedTime(new Date("2026-07-04T00:30:00Z"));
  await page.getByRole("button", { name: "Edit expense date", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Edit expense date" });
  const field = dialog.getByLabel("Expense date", { exact: true });
  await expect(field).toHaveText("July 2, 2026");
  await field.click();
  await page.getByRole("button", { name: /July 1st, 2026/ }).click();
  await expect(field).toHaveText("July 1, 2026");
  expenses.fail = 422;
  await dialog.getByRole("button", { name: "Save date" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Could not update expense date" })).toBeVisible();
  await expect(field).toHaveText("July 1, 2026");
  await expect(page.locator("time").first()).toHaveText("July 2, 2026");
  expenses.fail = 0;
  await dialog.getByRole("button", { name: "Save date" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.locator("time").first()).toHaveText("July 1, 2026");
  expect(expenses.calls).toEqual([
    { method: "PUT", body: { expenseDate: "2026-07-01" } },
    { method: "PUT", body: { expenseDate: "2026-07-01" } },
  ]);
  await page.getByRole("link", { name: "Back to Expenses", exact: true }).click();
  await expect(page.getByRole("link").filter({ hasText: "Dinner" }).locator("time").first()).toHaveText("July 1, 2026");
  await page.getByRole("link", { name: "Dashboard", exact: true }).first().click();
  await expect(page.getByRole("link").filter({ hasText: "Dinner" }).locator("time")).toHaveText("July 1, 2026");
});

for (const status of ["DRAFT", "READY", "CONFIRMED"] as const) {
  test(`${status}: only the creator can edit before confirmation; participants see the same day`, async ({ page, servers, expenses }) => {
    expenses.expense.status = status;
    await page.goto(`${servers.absent}expenses/expense`);
    await expect(page.getByRole("heading", { name: "Dinner", exact: true })).toBeVisible();
    const edit = page.getByRole("button", { name: "Edit expense date", exact: true });
    if (status === "CONFIRMED") await expect(edit).toBeHidden();
    else {
      await edit.click();
      const dialog = page.getByRole("dialog", { name: "Edit expense date" });
      await expect(dialog.getByLabel("Expense date", { exact: true })).toHaveText("July 2, 2026");
      await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
      await expect(dialog).toBeHidden();
    }
    expenses.expense.creator = { ...expenses.expense.creator, id: "friend", isUser: false, name: "Friend" };
    await page.reload();
    await expect(page.getByRole("heading", { name: "Dinner", exact: true })).toBeVisible();
    await expect(edit).toBeHidden();
    await expect(page.locator("time").first()).toHaveText("July 2, 2026");
    expect(expenses.calls).toEqual([]);
  });
}

test("expense date is primary on lists, detail and recent expenses without timezone drift", async ({ page, servers, expenses }) => {
  expenses.expense.status = "CONFIRMED";
  await page.goto(`${servers.absent}expenses`);
  await page.getByRole("tab", { name: /Confirmed/ }).click();
  const card = page.getByRole("link").filter({ hasText: "Dinner" });
  await expect(card.locator("time").first()).toHaveAttribute("datetime", "2026-07-02");
  await expect(card.locator("time").first()).toHaveText("July 2, 2026");
  await card.click();
  await expect(page.locator("time").first()).toHaveAttribute("datetime", "2026-07-02");
  await expect(page.locator("time").first()).toHaveText("July 2, 2026");
  await expect(page.getByText("Created July 3, 2026", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Dashboard", exact: true }).first().click();
  const recent = page.getByRole("link").filter({ hasText: "Dinner" });
  await expect(recent.locator("time")).toHaveAttribute("datetime", "2026-07-02");
  await expect(recent.locator("time")).toHaveText("July 2, 2026");
});

test("untouched new expense date uses the server default across UTC midnight and resets on reopen", async ({ page, servers, expenses }) => {
  await page.goto(`${servers.absent}expenses`);
  const newExpense = page.getByRole("button", { name: "New Expense" });
  await expect(newExpense).toBeVisible();
  await page.clock.setFixedTime(new Date("2026-07-04T23:59:00Z"));
  await newExpense.click();
  const dialog = page.getByRole("dialog", { name: "New Group Expense" });
  const field = dialog.getByLabel("Expense date", { exact: true });
  await field.click();
  await page.getByRole("button", { name: /July 1st, 2026/ }).click();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await newExpense.click();
  await expect(field).toHaveText("July 4, 2026");
  // Opening and dismissing the calendar does not select a date.
  await field.click();
  await page.keyboard.press("Escape");
  await page.clock.setFixedTime(new Date("2026-07-05T00:01:00Z"));
  expenses.expense.createdAt = "2026-07-05T00:01:00Z";
  await dialog.getByRole("button", { name: "Manual Input" }).click();
  await dialog.getByRole("button", { name: "Next: Add Participants" }).click();
  await expect.poll(() => expenses.calls).toEqual([
    { method: "POST", body: { description: "", currency: "IDR" } },
  ]);
});

test("explicitly choosing the preselected today sends that day across UTC midnight", async ({ page, servers, expenses }) => {
  await page.goto(`${servers.absent}expenses`);
  await expect(page.getByRole("button", { name: "New Expense" })).toBeVisible();
  await page.clock.setFixedTime(new Date("2026-07-04T23:59:00Z"));
  await page.getByRole("button", { name: "New Expense" }).click();
  const field = page.getByLabel("Expense date", { exact: true });
  await field.click();
  await page.getByRole("button", { name: /July 4th, 2026/ }).click();
  await expect(page.getByRole("grid")).toBeHidden();
  await page.clock.setFixedTime(new Date("2026-07-05T00:01:00Z"));
  await page.getByRole("button", { name: "Manual Input" }).click();
  await page.getByRole("button", { name: "Next: Add Participants" }).click();
  await expect.poll(() => expenses.calls).toEqual([
    { method: "POST", body: { description: "", currency: "IDR", expenseDate: "2026-07-04" } },
  ]);
});

for (const mode of ["create", "detail"] as const) {
  test(`${mode}: pending saves disable the open calendar and retain the date after failure`, async ({ page, servers, expenses }) => {
    await page.goto(`${servers.absent}${mode === "create" ? "expenses" : "expenses/expense"}`);
    const open = page.getByRole("button", { name: mode === "create" ? "New Expense" : "Edit expense date", exact: true });
    await expect(open).toBeVisible();
    await page.clock.setFixedTime(new Date("2026-07-04T00:30:00Z"));
    await open.click();
    const dialog = page.getByRole("dialog", { name: mode === "create" ? "New Group Expense" : "Edit expense date" });
    const field = dialog.getByLabel("Expense date", { exact: true });
    if (mode === "create") await dialog.getByRole("button", { name: "Manual Input" }).click();
    await field.click();
    await page.getByRole("button", { name: /July 1st, 2026/ }).click();
    await field.click();
    await expect(page.getByRole("grid")).toBeVisible();
    let release = () => {};
    expenses.pending = new Promise<void>(resolve => { release = resolve; });
    expenses.fail = 422;
    try {
      // Native form submission also covers a calendar that is already open.
      await dialog.locator("form").evaluate(form => {
        if (!(form instanceof HTMLFormElement)) throw new Error("Expected an expense form");
        form.requestSubmit();
      });
      await expect.poll(() => expenses.calls.length).toBe(1);
      await expect(field).toBeDisabled();
      await expect(page.getByRole("button", { name: /July 2nd, 2026/ })).toBeDisabled();
      await expect(page.getByRole("button", { name: "Go to the Previous Month" })).toBeDisabled();
      await expect(page.getByRole("button", { name: "Go to the Next Month" })).toBeDisabled();
      await expect(field).toHaveText("July 1, 2026");
    } finally {
      release();
    }
    await expect(page.getByRole("status").filter({ hasText: mode === "create" ? "Failed to create expense" : "Could not update expense date" })).toBeVisible();
    await expect(field).toBeEnabled();
    await expect(field).toHaveText("July 1, 2026");
    await page.keyboard.press("Escape");
    expenses.pending = undefined;
    expenses.fail = 0;
    await dialog.getByRole("button", { name: mode === "create" ? "Next: Add Participants" : "Save date" }).click();
    const method = mode === "create" ? "POST" : "PUT";
    const body = mode === "create" ? { description: "", currency: "IDR", expenseDate: "2026-07-01" } : { expenseDate: "2026-07-01" };
    await expect.poll(() => expenses.calls).toEqual([{ method, body }, { method, body }]);
  });
}

test.describe("UTC ceiling east of UTC", () => {
  test.use({ timezoneId: "Pacific/Kiritimati" });
  test("new expense still defaults to UTC today when the local calendar is tomorrow", async ({ page, servers }) => {
    await page.goto(`${servers.absent}expenses`);
    await expect(page.getByRole("button", { name: "New Expense" })).toBeVisible();
    await page.clock.setFixedTime(new Date("2026-07-04T12:30:00Z"));
    await page.getByRole("button", { name: "New Expense" }).click();
    const field = page.getByLabel("Expense date", { exact: true });
    await expect(field).toHaveText("July 4, 2026");
    await field.click();
    await expect(page.getByRole("gridcell").filter({ has: page.getByRole("button", { name: /July 4th, 2026/ }) })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByRole("button", { name: /July 5th, 2026/ })).toBeDisabled();
  });
});

test("new expense defaults to UTC today, blocks future dates and sends the selected calendar day", async ({ page, servers, expenses }) => {
  await page.goto(`${servers.absent}expenses`);
  await expect(page.getByRole("button", { name: "New Expense" })).toBeVisible();
  // Load TZDate before Playwright replaces Date, preserving the widget's timezone semantics.
  await page.clock.setFixedTime(new Date("2026-07-04T00:30:00Z"));
  await page.getByRole("button", { name: "New Expense" }).click();
  const field = page.getByLabel("Expense date", { exact: true });
  await expect(field).toHaveText("July 4, 2026");
  await field.click();
  await expect(page.getByRole("button", { name: /July 5th, 2026/ })).toBeDisabled();
  await page.getByRole("button", { name: /July 1st, 2026/ }).click();
  await expect(field).toHaveText("July 1, 2026");
  await page.getByRole("button", { name: "Manual Input" }).click();
  expenses.fail = 422;
  await page.getByRole("button", { name: "Next: Add Participants" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Failed to create expense" })).toBeVisible();
  await expect(field).toHaveText("July 1, 2026");
  expenses.fail = 0;
  await page.getByRole("button", { name: "Next: Add Participants" }).click();
  await expect.poll(() => expenses.calls).toEqual([
    { method: "POST", body: { description: "", currency: "IDR", expenseDate: "2026-07-01" } },
    { method: "POST", body: { description: "", currency: "IDR", expenseDate: "2026-07-01" } },
  ]);
});
