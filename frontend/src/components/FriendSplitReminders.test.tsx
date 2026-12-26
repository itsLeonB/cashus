import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { FriendSplitReminders } from "./FriendSplitReminders";
import { queryKeys } from "@/lib/queryKeys";

test("friend detail reminder section shows sent and received open meals", () => {
  const client = new QueryClient();
  client.setQueryData(queryKeys.splitReminders.open("friendship"), [
    { id: "a", senderProfileId: "me", description: "Lunch", mealDate: null },
    { id: "b", senderProfileId: "friend", description: "Dinner", mealDate: "2026-07-04T15:00:00.000Z" },
  ]);
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous={false} page /></MemoryRouter>
  </QueryClientProvider>);
  expect(html).toContain('aria-label="Send split reminder"');
  expect(html).toContain("Sent by you");
  expect(html).toContain("Sent by your friend");
  expect(html).toContain("Lunch");
  expect(html).toContain("Dinner");
  expect(html).toContain('dateTime="2026-07-04T15:00:00.000Z"');
  client.clear();
});

test("anonymous friend gets a private save form and the same reminder list", () => {
  const client = new QueryClient();
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous page /></MemoryRouter>
  </QueryClientProvider>);
  expect(html).toContain("Only you can see it until you link profiles.");
  expect(html).toContain('aria-label="Save split reminder"');
  expect(html).not.toContain("Send split reminder");
  expect(html).toContain("Open reminders");
  expect(html).not.toContain("data-reminder-inbox");
  client.clear();
});


const inboxCases = [
  { name: "loading without a successful result", senders: undefined, label: "count unavailable", dot: false },
  { name: "empty list", senders: [], label: "0 received open", dot: false },
  { name: "sent-only reminders", senders: ["me", "me"], label: "0 received open", dot: false },
  { name: "private reminders", senders: ["me"], anonymous: true, label: "0 received open", dot: false },
  { name: "one received reminder", senders: ["friend"], label: "1 received open", dot: true },
  { name: "several received reminders", senders: ["friend", "friend"], label: "2 received open", dot: true },
  { name: "mixed directions", senders: ["me", "friend", "friend"], label: "2 received open", dot: true },
];

for (const scenario of inboxCases) {
  test(`inbox renders ${scenario.name} without a visible count`, () => {
    const client = new QueryClient();
    if (scenario.senders) client.setQueryData(queryKeys.splitReminders.open("friendship"),
      scenario.senders.map((senderProfileId, id) => ({ id: String(id), senderProfileId })));
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><MemoryRouter>
      <FriendSplitReminders friendshipId="friendship" friendProfileId={scenario.anonymous ? "anonymous-friend" : "friend"} anonymous={scenario.anonymous ?? false} />
    </MemoryRouter></QueryClientProvider>);
    expect(html).toContain(`aria-label="Reminders, ${scenario.label}"`);
    expect(html).toContain('href="/friends/friendship/reminders"');
    expect(html).toContain(">Reminders");
    expect(html.match(/<span aria-hidden="true" class="[^"]*bg-destructive[^"]*"><\/span>/g) ?? []).toHaveLength(scenario.dot ? 1 : 0);
    expect(/>\d+<\/span>/.test(html)).toBe(false);
    client.clear();
  });
}

for (const cached of [false, true]) {
  test(`inbox shows unavailable data without a dot after ${cached ? "a failed refresh" : "an initial error"}`, async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const queryKey = queryKeys.splitReminders.open("friendship");
    if (cached) client.setQueryData(queryKey, [{ id: "a", senderProfileId: "friend" }]);
    await client.fetchQuery({ queryKey, queryFn: () => Promise.reject(new Error("Offline")) }).catch(() => undefined);
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><MemoryRouter>
      <FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous={false} />
    </MemoryRouter></QueryClientProvider>);
    expect(html).toContain('aria-label="Reminders, count unavailable"');
    expect(html).not.toContain("0 received open");
    expect(html).not.toContain("bg-destructive");
    expect(/>\d+<\/span>/.test(html)).toBe(false);
    expect(html).toContain('href="/friends/friendship/reminders"');
    client.clear();
  });
}
