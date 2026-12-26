import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/contexts/AuthContext";
import { queryKeys } from "@/lib/queryKeys";
import {
  persistNotificationContext,
  NotificationContext,
} from "@/lib/notificationPersistence";

/**
 * Track push clicks and deep links even when the signed-in layout is absent.
 */
export function useNotificationIntent() {
  const location = useLocation();
  const { isAuthenticated } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;

    const handleMessage = (event: MessageEvent) => {
      if (event.data?.type === "NOTIFICATION_CLICK") {
        // Service-worker messages are an external boundary.
        // oxlint-disable-next-line anti-slop/no-runtime-typeof
        if (typeof event.data.notificationId !== "string" || !event.data.notificationId.trim()) return;
        const id = event.data.notificationId;
        if (isAuthenticated) void queryClient.invalidateQueries({ queryKey: queryKeys.notifications.unread });
        const params = new URLSearchParams({ notification_id: id, source: "push" });
        // oxlint-disable-next-line anti-slop/no-runtime-typeof
        if (typeof event.data.reminderId === "string" && event.data.reminderId.trim()) {
          params.set("reminder_id", event.data.reminderId);
        }
        navigate({ pathname: isAuthenticated ? undefined : "/friends", search: `?${params}` }, { replace: true });
      }
    };

    navigator.serviceWorker.addEventListener("message", handleMessage);
    return () =>
      navigator.serviceWorker.removeEventListener("message", handleMessage);
  }, [navigate, queryClient, isAuthenticated]);

  useEffect(() => {
    const searchParams = new URLSearchParams(location.search);
    const notificationId = searchParams.get("notification_id");
    const source = searchParams.get("source");

    if (notificationId) {
      const context: NotificationContext = {
        notification_id: notificationId,
        source: source || "deep-link",
      };
      const reminderId = searchParams.get("reminder_id");
      if (reminderId?.trim()) context.reminder_id = reminderId;

      console.log("[NotificationIntent] Detected context in URL:", context);
      persistNotificationContext(context);
    }
  }, [location.search]);
}
