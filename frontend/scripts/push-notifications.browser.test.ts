import { expect, test } from "bun:test";
import { mkdtemp, rm, readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

interface CdpResponse {
  id: number;
  result?: unknown;
  error?: unknown;
}

interface EvaluateResponse {
  result: { value?: unknown };
  exceptionDetails?: unknown;
}

interface NavigateResponse {
  frameId: string;
  errorText?: string;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const chrome = process.env.CHROME_BIN || Bun.which("google-chrome") || Bun.which("chromium");
for (const { key, scenario, name } of [
  { key: undefined, scenario: "existing", name: "absent public key disables push" },
  { key: "", scenario: "existing", name: "empty public key disables push" },
  { key: "AQID", scenario: "", name: "configured public key enables push" },
  { key: "AQID", scenario: "existing", name: "configured push reuses a browser subscription" },
  { key: "AQID", scenario: "unsupported", name: "configured push keeps browser support checks" },
]) {
  test.skipIf(!chrome)(name, async () => {
    const profile = await mkdtemp(join(tmpdir(), "cashus-push-"));
    const server = await createServer({
      envDir: false,
      define: {
        "import.meta.env.VITE_VAPID_PUBLIC_KEY": JSON.stringify(key) ?? "undefined",
        "import.meta.env.VITE_API_BASE_URL": JSON.stringify("http://localhost:3000/api"),
      },
      server: { port: 0 },
    });
    let browser: ReturnType<typeof Bun.spawn> | undefined;
    let socket: WebSocket | undefined;
    try {
      await server.listen();
      browser = Bun.spawn([chrome!, "--headless", "--no-sandbox", "--disable-gpu", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"], { stdout: "ignore", stderr: "pipe" });
      const startupErrors = new Response(browser.stderr).text();
      let port = "";
      for (let i = 0; i < 300; i++) {
        try { port = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0]; break; } catch {
          if (browser.exitCode !== null) break;
          await Bun.sleep(50);
        }
      }
      if (!port) {
        browser.kill();
        await browser.exited;
        throw new Error(`Chrome startup failed: ${await startupErrors}`);
      }
      const targets: unknown = await (await fetch(`http://localhost:${port}/json`)).json();
      const target: unknown = Array.isArray(targets) ? targets.find((target: unknown) => isRecord(target) && target.type === "page") : undefined;
      if (!isRecord(target) || typeof target.webSocketDebuggerUrl !== "string") throw new Error("Chrome page target missing");
      socket = new WebSocket(target.webSocketDebuggerUrl);
      await new Promise<void>((resolve, reject) => { socket!.onopen = () => resolve(); socket!.onerror = reject; });
      let id = 0;
      const pending = new Map<number, (response: CdpResponse) => void>();
      socket.onmessage = (event) => {
        const response: unknown = JSON.parse(String(event.data));
        if (!isRecord(response) || typeof response.id !== "number") return;
        pending.get(response.id)?.({ id: response.id, result: response.result, error: response.error });
        pending.delete(response.id);
      };
      async function command(method: "Runtime.evaluate", params: Record<string, unknown>): Promise<EvaluateResponse>;
      async function command(method: "Page.navigate", params: Record<string, unknown>): Promise<NavigateResponse>;
      async function command(method: "Runtime.evaluate" | "Page.navigate", params: Record<string, unknown>): Promise<EvaluateResponse | NavigateResponse> {
        const result = await new Promise<unknown>((resolve, reject) => {
          const current = ++id;
          pending.set(current, (message) => message.error !== undefined ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result));
          socket!.send(JSON.stringify({ id: current, method, params }));
        });
        if (!isRecord(result)) throw new Error(`Invalid ${method} response`);
        if (method === "Runtime.evaluate") {
          if (!isRecord(result.result)) throw new Error("Invalid Runtime.evaluate result");
          return { result: { value: result.result.value }, exceptionDetails: result.exceptionDetails };
        }
        if (typeof result.frameId !== "string" || (result.errorText !== undefined && typeof result.errorText !== "string")) throw new Error("Invalid Page.navigate result");
        return { frameId: result.frameId, errorText: result.errorText };
      }
      const evaluate = async (expression: string): Promise<unknown> => {
        const result = await command("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
        if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
        return result.result.value;
      };
      const wait = async (expression: string) => {
        for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await Bun.sleep(50); }
        throw new Error(`Timed out: ${expression}: ${await evaluate("document.body.innerText")}`);
      };
      await command("Page.navigate", { url: `${server.resolvedUrls!.local[0]}scripts/__fixtures__/push-notifications.html?${scenario}` });
      await wait("!!document.querySelector('#push-state')");
      if (scenario !== "unsupported") await wait("JSON.parse(document.querySelector('#push-state').textContent).isSupported");
      expect(await evaluate("JSON.parse(document.querySelector('#push-state').textContent).isEnabled")).toBe(Boolean(key));
      expect(await evaluate("document.body.textContent.includes('Push Notifications')")).toBe(Boolean(key));
      expect(await evaluate("document.body.textContent.includes('not supported')")).toBe(false);
      expect(await evaluate("document.body.textContent.includes('Reset Password')")).toBe(true);
      if (key && scenario !== "unsupported") {
        // Use the real profile control with the real hook and API client.
        await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent === 'Enable').click()");
        await wait("document.body.textContent.includes('You are receiving notifications') && window.pushCalls.requests.some(call => call.path.endsWith('/push/subscribe'))");
        expect(await evaluate("window.pushCalls")).toMatchObject({ permission: 1, subscriptionReads: 1, subscriptions: scenario === "existing" ? 0 : 1 });
        expect(await evaluate("window.pushCalls.requests.filter(call => call.path.endsWith('/push/subscribe'))")).toEqual([
          { path: "/api/v1/push/subscribe", body: { endpoint: "https://push.example/device", keys: { p256dh: "public", auth: "auth" } } },
        ]);
      } else {
        if (key) expect(await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent === 'Enable').disabled")).toBe(true);
        // Direct callers must not prompt or subscribe when disabled or unsupported.
        await evaluate("document.querySelector('#enable-probe').click()");
        expect(await evaluate("window.pushCalls")).toMatchObject({ permission: 0, subscriptionReads: 0, subscriptions: 0 });
        expect(await evaluate("window.pushCalls.requests.some(call => call.path.endsWith('/push/subscribe'))")).toBe(false);
      }
    } finally {
      socket?.close();
      browser?.kill();
      if (browser) await browser.exited;
      await server.close();
      await rm(profile, { recursive: true, force: true });
    }
  }, 30000);
}
