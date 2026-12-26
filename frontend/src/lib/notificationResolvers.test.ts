import { expect, test } from "bun:test";
import type { Notification } from "./api/notifications";
import { resolveNotificationRoute } from "./notificationResolvers";

const reminderAlert: Notification = {
  id: "notification", type: "split-reminder-created", entityType: "split-reminder",
  entityId: "11111111-1111-4111-8111-111111111111", metadata: {},
  title: "New split reminder", createdAt: "2026-12-26T00:00:00Z",
};

test("new split reminder alerts use the access-checked reminder route without metadata", () => {
  expect(resolveNotificationRoute(reminderAlert)).toBe("/split-reminders/11111111-1111-4111-8111-111111111111");
});

test("reminder entity IDs stay within one route segment", () => {
  expect(resolveNotificationRoute({ ...reminderAlert, entityId: "id/with?query#fragment" }))
    .toBe("/split-reminders/id%2Fwith%3Fquery%23fragment");
});

test("existing notification destinations and the unknown-type fallback stay unchanged", () => {
  expect(resolveNotificationRoute({ ...reminderAlert, type: "debt-created", metadata: { friendshipId: "friendship" } })).toBe("/friends/friendship");
  expect(resolveNotificationRoute({ ...reminderAlert, type: "debt-created" })).toBe("/friends");
  expect(resolveNotificationRoute({ ...reminderAlert, type: "friend-request-received" })).toBe("/friends?tab=requests");
  expect(resolveNotificationRoute({ ...reminderAlert, type: "friendship-created", entityId: "friendship" })).toBe("/friends/friendship");
  expect(resolveNotificationRoute({ ...reminderAlert, type: "expense-confirmed", entityId: "expense" })).toBe("/expenses/expense");
  expect(resolveNotificationRoute({ ...reminderAlert, type: "unknown" })).toBe("/dashboard");
});
