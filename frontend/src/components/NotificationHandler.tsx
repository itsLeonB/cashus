import { useEffect, useRef, useMemo, useState } from "react";
import { useLocation, useSearchParams, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/queryKeys";
import {
  useUnreadNotifications,
  useMarkNotificationAsRead,
} from "@/hooks/useApi";
import { resolveNotificationRoute } from "@/lib/notificationResolvers";
import {
  getNotificationContext,
  clearNotificationContext,
} from "@/lib/notificationPersistence";

export function NotificationHandler() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const notificationId = searchParams.get("notification_id");
  const reminderId = searchParams.get("reminder_id");
  const lastProcessedId = useRef<string | null>(null);
  const lastRefetchedId = useRef<string | null>(null);
  const [missingId, setMissingId] = useState<string | null>(null);
  const { pathname } = useLocation();
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => { setUnavailable(false); }, [pathname]);

  const {
    data: notifications,
    isSuccess,
    isError,
    error,
    refetch,
    isFetching,
  } = useUnreadNotifications();
  const notification = useMemo(
    () => notifications?.find((n) => n.id === notificationId),
    [notifications, notificationId],
  );

  const markAsRead = useMarkNotificationAsRead();

  // Restore notificationId from persistence if missing from URL
  useEffect(() => {
    if (!notificationId) {
      lastProcessedId.current = null;
      lastRefetchedId.current = null;
      setMissingId(null);
      const persisted = getNotificationContext();
      if (persisted) {
        console.log(
          "[NotificationHandler] Restoring context from persistence:",
          persisted,
        );
        // Put it back in the URL to trigger the normal flow
        const params = new URLSearchParams({ notification_id: persisted.notification_id, source: persisted.source });
        if (persisted.reminder_id) params.set("reminder_id", persisted.reminder_id);
        navigate(
          { search: `?${params}` },
          { replace: true },
        );
      }
    }
  }, [notificationId, navigate]);

  // Force refetch if we have an ID but it's not in the list
  useEffect(() => {
    if (
      notificationId &&
      isSuccess &&
      !notification &&
      !reminderId &&
      !isFetching &&
      lastRefetchedId.current !== notificationId
    ) {
      console.log(
        "[NotificationHandler] ID not found in list, forcing refetch...",
      );
      lastRefetchedId.current = notificationId;
      void refetch().then(result => {
        if (result.isSuccess && !result.data.some(item => item.id === notificationId)) {
          setMissingId(notificationId);
        }
      });
    }
  }, [notificationId, reminderId, isSuccess, notification, isFetching, refetch]);

  useEffect(() => {
    if (notificationId && !reminderId && !notification && missingId === notificationId) {
      lastProcessedId.current = notificationId;
      clearNotificationContext();
      setUnavailable(true);
      navigate({ search: "" }, { replace: true });
    }
  }, [notificationId, reminderId, notification, missingId, navigate]);

  useEffect(() => {
    if (
      notificationId &&
      (reminderId || (isSuccess && notification)) &&
      notificationId !== lastProcessedId.current
    ) {
      console.log(
        "[NotificationHandler] Processing notification:",
        notificationId,
        notification,
      );
      lastProcessedId.current = notificationId;
      setUnavailable(false);

      // Mark as read in the background
      markAsRead.mutate(notificationId);

      // Resolve route and navigate
      const route = reminderId
        ? `/split-reminders/${encodeURIComponent(reminderId)}`
        : resolveNotificationRoute(notification);
      if (route) {
        const detailId = reminderId || (notification?.type === "split-reminder-created" && notification.entityId);
        if (detailId) void queryClient.invalidateQueries({ queryKey: queryKeys.splitReminders.detail(detailId) });
        console.log("[NotificationHandler] Redirecting to:", route);
        // Clear persistence context as we are now consuming it
        clearNotificationContext();
        navigate(route, { replace: true });
      }
    }
  }, [notificationId, reminderId, notification, isSuccess, navigate, markAsRead, queryClient]);

  // Log error if unread notifications fetch fails
  useEffect(() => {
    if (notificationId && isError) {
      console.error(
        "[NotificationHandler] Failed to fetch unread notifications:",
        error,
      );
    }
  }, [notificationId, isError, error]);

  return unavailable ? <p role="alert">This notification is no longer available.</p> : null;
}
