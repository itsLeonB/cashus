/**
 * Centralized route resolver for notifications.
 * Maps notification type + entityId to application routes.
 */

import { Notification } from "./api/notifications";

type NotificationConfig = {
  route: (notification: Notification) => string;
};

const notificationConfigs = {
  "debt-created": {
    route: (notification) => {
      const metadata = notification.metadata;
      if (metadata["friendshipId"]) {
        return `/friends/${metadata["friendshipId"]}`;
      }
      return "/friends";
    },
  },

  "friend-request-received": {
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    route: (_) => "/friends?tab=requests",
  },

  "friendship-created": {
    route: (notification) => `/friends/${notification.entityId}`,
  },

  "split-reminder-created": {
    route: (notification) => `/split-reminders/${encodeURIComponent(notification.entityId)}`,
  },

  "expense-confirmed": {
    route: (notification) => `/expenses/${notification.entityId}`,
  },
} satisfies Record<string, NotificationConfig>;

/**
 * Resolves a notification to an application route.
 * Returns the appropriate route based on notification type and entity ID.
 * Falls back to dashboard for unknown notification types.
 */
export function resolveNotificationRoute(notification: Notification): string {
  return (
    notificationConfigs[notification.type]?.route(notification) || "/dashboard"
  );
}
