import { expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

type PushData = { notification_id?: unknown; reminder_id?: unknown; description?: string };
type PushPayload = { title?: string; data?: PushData };
type WorkerMessage = { type: string; notificationId: string; reminderId?: string };
type WorkerEvent = {
  data?: { json: () => PushPayload };
  notification?: { data: PushData; close: () => void };
  waitUntil?: (promise: Promise<void>) => void;
};

function worker() {
  const handlers = new Map<string, (event: WorkerEvent) => void>();
  const displayed: { title: string; data: PushData }[] = [];
  const opened: string[] = [];
  const messages: WorkerMessage[] = [];
  let focused = 0;
  const windows: { url: string; focus: () => Promise<void>; postMessage: (message: WorkerMessage) => void }[] = [];
  runInNewContext(readFileSync(new URL("../../public/sw.js", import.meta.url), "utf8"), {
    URL, URLSearchParams,
    self: {
      location: { origin: "https://cashus.test" },
      addEventListener: (type: string, handler: (event: WorkerEvent) => void) => handlers.set(type, handler),
      registration: { showNotification: async (title: string, options: { data: PushData }) => { displayed.push({ title, data: options.data }); } },
      clients: {
        matchAll: async () => windows,
        openWindow: async (url: string) => { opened.push(url); },
      },
    },
  });
  return {
    displayed, opened, messages,
    get focused() { return focused; },
    addWindow(url = "https://cashus.test/friends") {
      windows.push({ url, focus: async () => { focused++; }, postMessage: message => { messages.push(message); } });
    },
    async dispatch(type: string, event: WorkerEvent) {
      const pending: Promise<void>[] = [];
      const handler = handlers.get(type);
      if (!handler) throw new Error(`${type} handler must exist in production worker`);
      handler({ ...event, waitUntil: (promise: Promise<void>) => pending.push(promise) });
      await Promise.all(pending);
    },
  };
}

for (const warm of [true, false]) {
  test(`notification click ${warm ? "focuses an app window and passes both IDs" : "opens a same-origin encoded URL"}`, async () => {
    const sw = worker();
    sw.addWindow("https://other.test/");
    if (warm) sw.addWindow();
    let closed = false;
    await sw.dispatch("notificationclick", { notification: {
      data: { notification_id: "alert&1", reminder_id: "meal/1" },
      close: () => { closed = true; },
    } });
    expect(closed).toBe(true);
    expect(sw.focused).toBe(warm ? 1 : 0);
    expect(sw.messages).toEqual(warm ? [{ type: "NOTIFICATION_CLICK", notificationId: "alert&1", reminderId: "meal/1" }] : []);
    expect(sw.opened).toEqual(warm ? [] : ["https://cashus.test/friends?notification_id=alert%261&source=push&reminder_id=meal%2F1"]);
  });
}

test("legacy pushes retain the alert ID without a reminder hint", async () => {
  const sw = worker();
  await sw.dispatch("push", { data: { json: () => ({ title: "New expense", data: { notification_id: "expense-alert" } }) } });
  expect(sw.displayed).toEqual([{ title: "New expense", data: { notification_id: "expense-alert" } }]);
  await sw.dispatch("notificationclick", { notification: { data: sw.displayed[0].data, close: () => {} } });
  expect(sw.opened).toEqual(["https://cashus.test/friends?notification_id=expense-alert&source=push"]);
});

for (const id of [null, {}, ["alert"], 42, "", " "]) {
  test(`push and click reject non-scalar or empty alert ID ${JSON.stringify(id)}`, async () => {
    const sw = worker();
    await sw.dispatch("push", { data: { json: () => ({ title: "New split reminder", data: { notification_id: id } }) } });
    await sw.dispatch("notificationclick", { notification: { data: { notification_id: id }, close: () => {} } });
    expect(sw.displayed).toEqual([]);
    expect(sw.opened).toEqual([]);
    expect(sw.messages).toEqual([]);
  });
}

test("missing or malformed push payload does not display a notification", async () => {
  const sw = worker();
  await sw.dispatch("push", {});
  await sw.dispatch("push", { data: { json: () => { throw new SyntaxError("Invalid JSON"); } } });
  expect(sw.displayed).toEqual([]);
});

test("non-scalar reminder hints do not change legacy click behavior", async () => {
  const sw = worker();
  await sw.dispatch("push", { data: { json: () => ({ title: "New split reminder", data: { notification_id: "alert", reminder_id: ["meal"] } }) } });
  expect(sw.displayed).toEqual([{ title: "New split reminder", data: { notification_id: "alert" } }]);
  await sw.dispatch("notificationclick", { notification: { data: { notification_id: "alert", reminder_id: { id: "meal" } }, close: () => {} } });
  expect(sw.opened).toEqual(["https://cashus.test/friends?notification_id=alert&source=push"]);
});

test("push displays the supplied title and retains only scalar route IDs", async () => {
  const sw = worker();
  await sw.dispatch("push", { data: { json: () => ({ title: "New split reminder", data: { notification_id: "alert&1", reminder_id: "meal/1", description: "Private dinner" } }) } });
  expect(sw.displayed).toEqual([{ title: "New split reminder", data: { notification_id: "alert&1", reminder_id: "meal/1" } }]);
});
