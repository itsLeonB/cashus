import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/contexts/AuthContext";
import { usePushNotifications } from "@/hooks/usePushNotifications";
import ProfilePage from "@/pages/ProfilePage";

// Fake only the browser push and HTTP boundaries; run the real hooks and profile.
const calls = { permission: 0, subscriptionReads: 0, subscriptions: 0, requests: [] as { path: string; body: unknown }[] };
Object.assign(window, { pushCalls: calls });
const scenario = location.search.slice(1);
if (scenario === "unsupported") Reflect.deleteProperty(window, "PushManager");
const subscription = { toJSON: () => ({ endpoint: "https://push.example/device", keys: { p256dh: "public", auth: "auth" } }) };
Object.defineProperty(window, "Notification", { configurable: true, value: {
  permission: "default",
  requestPermission: async () => { calls.permission++; return "granted"; },
} });
Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: {
  ready: Promise.resolve({ pushManager: {
    getSubscription: async () => { calls.subscriptionReads++; return scenario === "existing" ? subscription : null; },
    subscribe: async () => {
      calls.subscriptions++;
      return subscription;
    },
  } }),
} });
window.fetch = async (url, init) => {
  const path = new URL(String(url), location.origin).pathname;
  calls.requests.push({ path, body: init?.body ? JSON.parse(String(init.body)) : null });
  return path.endsWith("/push/subscribe") ? new Response(null, { status: 204 }) : Response.json([]);
};

function HookProbe() {
  const { isEnabled, isSupported, permission, enableNotifications, isLoading } = usePushNotifications();
  return <>
    <output id="push-state">{JSON.stringify({ isEnabled, isSupported, permission, isLoading })}</output>
    <button id="enable-probe" onClick={enableNotifications}>Call hook directly</button>
  </>;
}

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
    <AuthProvider><HookProbe /><ProfilePage /></AuthProvider>
  </QueryClientProvider>,
);
