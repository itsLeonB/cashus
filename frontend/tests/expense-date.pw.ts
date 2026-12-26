import { z } from "zod";
import { test as base, expect } from "./fixtures";
import type { GroupExpenseResponse } from "../src/lib/api/types";

const createBody = z.strictObject({ description: z.string().optional(), currency: z.string(), expenseDate: z.iso.date().optional() });
const updateBody = z.strictObject({ expenseDate: z.iso.date() });
type ExpenseApi = { expense: GroupExpenseResponse; fail: number; pending?: Promise<void>; calls: { method: string; body: unknown }[] };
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
    await context.route("http://cashus-api.invalid/api/v1/group-expenses**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();
      const json = (data: unknown, status = 200) => route.fulfill({ status, json: { data } });
      if (method === "GET") {
        if (url.pathname === "/api/v1/group-expenses/fee-calculation-methods") { await json([]); return; }
        if (url.pathname === "/api/v1/group-expenses/expense") { await json(state.expense); return; }
        if (url.pathname === "/api/v1/group-expenses/recent") { await json([state.expense]); return; }
        if (url.pathname === "/api/v1/group-expenses") {
          const status = url.searchParams.get("status");
          const ownership = url.searchParams.get("ownership");
          await json((status === state.expense.status || status === "UNCONFIRMED" && state.expense.status !== "CONFIRMED") &&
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
      // The shared fixture rejects unknown requests.
      await route.fallback();
    });
    await use(state);
  }, { auto: true }],
});

test.use({ timezoneId: "America/Los_Angeles" });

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
