import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/contexts/AuthContext";
import { usePushNotifications } from "@/hooks/usePushNotifications";
import ProfilePage from "@/pages/ProfilePage";

const calls = { permission: 0, subscriptionReads: 0, subscriptions: 0 };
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
    subscribe: async () => { calls.subscriptions++; return subscription; },
  } }),
} });
function HookProbe() {
  const state = usePushNotifications();
  return <>
    <output id="push-state">{JSON.stringify({ isEnabled: state.isEnabled, isSupported: state.isSupported })}</output>
    <button id="enable-probe" onClick={state.enableNotifications}>Call hook directly</button>
  </>;
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
    <BrowserRouter><AuthProvider><HookProbe /><ProfilePage /></AuthProvider></BrowserRouter>
  </QueryClientProvider>,
);
