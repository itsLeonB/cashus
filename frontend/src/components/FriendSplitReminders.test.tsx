import { expect, test } from "bun:test";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { FriendSplitReminders } from "./FriendSplitReminders";
import { queryKeys } from "@/lib/queryKeys";

test("friend detail reminder section shows sent and received open meals", () => {
  const client = new QueryClient();
  client.setQueryData(queryKeys.splitReminders.open("friendship"), [
    { id: "a", senderProfileId: "me", description: "Lunch", mealDate: null, status: "OPEN" },
    { id: "b", senderProfileId: "friend", description: "Dinner", mealDate: "2026-07-04T15:00:00.000Z", status: "OPEN" },
  ]);
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous={false} page /></MemoryRouter>
  </QueryClientProvider>);
  expect(html).toContain('aria-label="Send split reminder"');
  expect(html).toContain("Sent");
  expect(html).toContain("Received");
  expect(html).toContain("Lunch");
  expect(html).toContain("Dinner");
  expect(html).toContain('dateTime="2026-07-04T15:00:00.000Z"');
  expect(html).toContain("OPEN");
  client.clear();
});

test("anonymous friend gets an explanation and no send controls", () => {
  const client = new QueryClient();
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous page /></MemoryRouter>
  </QueryClientProvider>);
  expect(html).toContain("Split reminders need a real profile.");
  expect(html).not.toContain("<form");
  client.clear();
});


test("inbox counts only received open reminders and hides zero", () => {
  const client = new QueryClient();
  const render = () => renderToStaticMarkup(<QueryClientProvider client={client}><MemoryRouter>
    <FriendSplitReminders friendshipId="friendship" friendProfileId="friend" anonymous={false} />
  </MemoryRouter></QueryClientProvider>);
  expect(render()).toContain('aria-label="Reminders, count unavailable"');
  expect(render()).toContain(">Reminders");
  client.setQueryData(queryKeys.splitReminders.open("friendship"), [
    { id: "a", senderProfileId: "friend", status: "OPEN" },
    { id: "b", senderProfileId: "me", status: "OPEN" },
    { id: "c", senderProfileId: "friend", status: "CLOSED" },
  ]);
  expect(render()).toContain('aria-label="Reminders, 1 received open"');
  client.setQueryData(queryKeys.splitReminders.open("friendship"), []);
  expect(render()).toContain("0 received open");
  expect(render()).not.toContain("bg-destructive");
  client.clear();
});
