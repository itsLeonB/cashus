import { expect, test } from "bun:test";
import { mkdtemp, rm, readFile, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

// No DOM test package: use a real installed Chrome. CI must set CHROME_BIN.
const chrome = process.env.CHROME_BIN || Bun.which("google-chrome") || Bun.which("chromium");
test.skipIf(!chrome)("live reminder form: keyboard, retries, duplicate guard and list refresh", async () => {
  const profile = await mkdtemp(join(tmpdir(), "cashus-browser-"));
  const server = await createServer({ server: { port: 0 } });
  let browser: ReturnType<typeof Bun.spawn> | undefined;
  let socket: WebSocket | undefined;
  try {
    await server.listen();
    // Regression: Chrome can create this file before it writes the debugging port.
    await writeFile(join(profile, "DevToolsActivePort"), "");
    browser = Bun.spawn([chrome!, "--headless", "--no-sandbox", "--disable-gpu", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"], { stdout: "ignore", stderr: "pipe" });
    const startupErrors = new Response(browser.stderr).text();
    let port = "";
    const startedAt = performance.now();
    // Cold CI startup can exceed five seconds; leave the remaining test budget for UI assertions.
    while (performance.now() - startedAt < 15000) {
      try {
        const candidate = (await readFile(join(profile, "DevToolsActivePort"), "utf8")).split("\n")[0];
        if (/^\d+$/.test(candidate) && Number(candidate) > 0 && Number(candidate) <= 65535) {
          port = candidate;
          break;
        }
      } catch { /* Chrome has not created the port file yet. */ }
      if (browser.exitCode !== null) break;
      await Bun.sleep(50);
    }
    if (!port) {
      const reason = browser.exitCode === null ? "startup deadline reached while process alive" : `exited early (${browser.exitCode})`;
      browser.kill();
      const code = await browser.exited;
      throw new Error(`Chrome ${reason} after ${Math.round(performance.now() - startedAt)}ms (shutdown exit ${code}): ${await startupErrors}`);
    }
    console.info(`Chrome ready after ${Math.round(performance.now() - startedAt)}ms`);
    const targets = await (await fetch(`http://localhost:${port}/json`)).json();
    socket = new WebSocket(targets.find((target: { type: string }) => target.type === "page").webSocketDebuggerUrl);
    await new Promise<void>((resolve, reject) => { socket!.onopen = () => resolve(); socket!.onerror = reject; });
    let id = 0;
    const pending = new Map<number, (result: any) => void>();
    socket.onmessage = (event) => { const result = JSON.parse(String(event.data)); pending.get(result.id)?.(result); pending.delete(result.id); };
    const command = (method: string, params = {}) => new Promise<any>((resolve, reject) => {
      const current = ++id;
      pending.set(current, (message) => message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result));
      socket!.send(JSON.stringify({ id: current, method, params }));
    });
    const evaluate = async (expression: string) => {
      const result = await command("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
      if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
      return result.result.value;
    };
    const wait = async (expression: string) => {
      for (let i = 0; i < 100; i++) { if (await evaluate(expression)) return; await Bun.sleep(50); }
      throw new Error(`Timed out: ${expression}: ${await evaluate("JSON.stringify({requests: window.requests, calls: window.mockCalls, path: location.pathname, token: localStorage.getItem('csrfToken'), body: document.body.innerText, value: document.querySelector('input')?.value})")}`);
    };
    const edit = async (value: string, field = "description") => {
      await evaluate(`{ const input = document.querySelector('input[name=${field}]'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)}); input.dispatchEvent(new Event('input', { bubbles: true })); input.focus(); }`);
    };
    const enter = async () => {
      await evaluate("document.querySelector('input[name=description]').focus()");
      await command("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", text: "\r", windowsVirtualKeyCode: 13 });
      await command("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    };
    await command("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
    await command("Emulation.setLocaleOverride", { locale: "en-US" });
    await command("Page.navigate", { url: `${server.resolvedUrls!.local[0]}scripts/__fixtures__/split-reminders.html` });
    await wait("!!document.querySelector('[data-reminder-inbox]')");
    expect(await evaluate("document.querySelector('h1').textContent.trim()")).toBe("Test Friend");
    expect(await evaluate("[...document.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === 'Transfer Methods' && b.getClientRects().length > 0)")).toBe(true);
    await evaluate("document.querySelector('[data-reminder-inbox]').click()");
    await wait("!!document.querySelector('input[name=description]')");
    expect(await evaluate("document.activeElement.textContent")).toBe("Split reminders");
    await wait("window.calls.some(call => call.path.endsWith('/split-reminders'))");
    expect(await evaluate("window.calls.filter(call => call.path.endsWith('/split-reminders')).every(call => call.method === 'GET' && call.path.endsWith('/friendships/friendship/split-reminders'))")).toBe(true);
    expect(await evaluate("fetch('/friendships/friend/split-reminders').then(response => response.status)")).toBe(404);
    expect(await evaluate("fetch('/friendships/friend/split-reminders', {method: 'POST', body: '{}'}).then(response => response.status)")).toBe(404);
    await evaluate("window.calls = []");
    expect(await evaluate("document.querySelector('label[for=split-description]').control.name")).toBe("description");
    expect(await evaluate("document.querySelector('label[for=split-meal-date]').control.name")).toBe("mealDate");
    await edit("2026-07-04", "mealDate");
    await edit("Lunch");
    await enter();
    await wait("window.requests.length === 1 && !document.querySelector('fieldset').disabled");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Lunch");
    expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe("2026-07-04");
    expect(await evaluate("document.querySelector('[role=alert]').textContent.length > 0")).toBe(true);
    expect(await evaluate("window.requests[0].data.mealDate")).toBe("2026-07-03T15:00:00.000Z");
    expect(await evaluate("window.requests.every(request => !request.headers['idempotency-key'])")).toBe(true);
    await evaluate("window.failureStatus = 409");
    await command("Emulation.setTimezoneOverride", { timezoneId: "America/Los_Angeles" });
    await enter();
    await wait("window.requests.length === 2 && !document.querySelector('fieldset').disabled");
    expect(await evaluate("window.requests[1].data.mealDate")).toBe("2026-07-03T15:00:00.000Z");
    expect(await evaluate("document.querySelector('[role=alert]').textContent")).toContain("This meal already has an open reminder.");
    await edit("Lunch   ");
    expect(await evaluate("document.querySelector('[role=alert]').textContent")).toBe("");
    await enter();
    await wait("window.requests.length === 3 && !document.querySelector('fieldset').disabled");
    expect(await evaluate("window.requests[2].data.description")).toBe("Lunch");
    await edit("2026-07-05", "mealDate");
    expect(await evaluate("document.querySelector('[role=alert]').textContent")).toBe("");
    await enter();
    await wait("window.requests.length === 4 && !document.querySelector('fieldset').disabled");
    expect(await evaluate("window.requests[3].data.mealDate")).toBe("2026-07-05T07:00:00.000Z");
    await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent === 'Back to friend').click()");
    await wait("!!document.querySelector('[data-reminder-inbox]')");
    await wait("document.activeElement.hasAttribute('data-reminder-inbox')");
    await evaluate("document.querySelector('[data-reminder-inbox]').click()");
    await wait("!!document.querySelector('input[name=description]')");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Lunch   ");
    expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe("2026-07-05");
    await command("Emulation.setTimezoneOverride", { timezoneId: "Asia/Tokyo" });
    await edit("Dinner");
    await evaluate("window.hold = true; window.fail = false");
    const reminderGetsBeforeSend = await evaluate("window.calls.filter(call => call.method === 'GET' && call.path.endsWith('/split-reminders')).length");
    await enter();
    await wait("window.requests.length === 5 && document.querySelector('fieldset').disabled");
    expect(await evaluate("[...document.querySelectorAll('fieldset input, fieldset button')].every(control => control.matches(':disabled'))")).toBe(true);
    // Even direct submit events cannot bypass the in-flight ref guard.
    await evaluate("document.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))");
    expect(await evaluate("window.requests.length")).toBe(5);
    await evaluate("window.release()");
    await wait("!!document.querySelector('li') && document.querySelector('li').textContent.includes('Dinner')");
    expect(await evaluate("window.calls.filter(call => call.method === 'POST').map(call => call.path.slice(call.path.indexOf('/friendships/')))")).toEqual(
      Array(5).fill("/friendships/friendship/split-reminders"),
    );
    expect(await evaluate("window.calls.filter(call => call.method === 'GET' && call.path.endsWith('/split-reminders')).length")).toBeGreaterThan(reminderGetsBeforeSend);
    expect(await evaluate("window.calls.filter(call => call.method === 'GET' && call.path.endsWith('/split-reminders')).every(call => call.path.endsWith('/friendships/friendship/split-reminders'))")).toBe(true);
    expect(await evaluate("document.querySelector('time').dateTime")).toBe("2026-07-04T15:00:00.000Z");
    expect(await evaluate("document.querySelector('time').textContent")).toBe("7/5/2026");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("");
    expect(await evaluate("document.body.textContent.includes('Split reminder sent.')")).toBe(true);
    expect(await evaluate("window.requests.every(request => !('idempotency-key' in request.headers))")).toBe(true);

    // Exercise the actual App router with only the HTTP boundary mocked.
    await command("Page.enable");
    await command("Page.addScriptToEvaluateOnNewDocument", { source: `
      localStorage.setItem('csrfToken', 'fixture-only');
      window.mockCalls = [];
      const originalFetch = window.fetch.bind(window);
      window.fetch = async (input, init = {}) => {
        const url = String(input);
        if (!url.includes('/api/v1/')) return originalFetch(input, init);
        const path = new URL(url).pathname;
        const method = init.method || 'GET';
        window.mockCalls.push({path, method});
        if (path.endsWith('/split-reminders') && method === 'POST') {
          if (window.mockHold) await new Promise(resolve => { window.release = resolve; });
          window.mockCompleted = (window.mockCompleted || 0) + 1;
          return window.mockFail === false ? Response.json({data:{}}) : Response.json({detail:'Failed'}, {status:500});
        }
        let data = [];
        if (path.endsWith('/profile')) data = {id:'me', name:'Me', email:'me@example.test', isOnboarded:true, homeCurrency:'IDR'};
        else if (/\\/friendships\\/(friendship|second|anonymous)$/.test(path)) data = {friend:{profileId:'friend',name:sessionStorage.getItem('mockFriendName') || 'Test Friend',type:path.endsWith('/anonymous')?'ANON':'REAL',slug:'test-friend',createdAt:'2026-01-01T00:00:00Z'}, balancesPerCurrency:JSON.parse(sessionStorage.getItem('mockBalances') || 'null') || {IDR:{netBalance:'1000000'}}};
        else if (path.endsWith('/split-reminders')) data = [{id:'a',senderProfileId:'friend',status:'OPEN',description:'Dinner',mealDate:null},{id:'b',senderProfileId:'me',status:'OPEN',description:'Lunch',mealDate:null}];
        return Response.json({data});
      };
    ` });
    await command("Page.navigate", { url: `${server.resolvedUrls!.local[0]}friends/friendship/reminders` });
    await wait("location.pathname === '/friends/friendship/reminders' && !!window.mockCalls && !!document.querySelector('input[name=description]')");
    await wait("document.activeElement?.textContent === 'Split reminders'");
    expect(await evaluate("location.pathname")).toBe("/friends/friendship/reminders");
    await edit("Production draft");
    await enter();
    await wait("window.mockCalls.some(c => c.method === 'POST' && c.path.endsWith('/split-reminders')) && !!document.querySelector('[role=alert]')?.textContent");
    await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent === 'Back to friend').click()");
    await wait("!!document.querySelector('[data-reminder-inbox]')");
    await wait("document.activeElement.hasAttribute('data-reminder-inbox')");
    expect(await evaluate(`(() => {
      const content = document.querySelector('h1').closest('.p-4');
      content.style.width = '348px';
      content.style.boxSizing = 'content-box';
      const actions = [...content.querySelectorAll('button,a')].filter(a => a.getClientRects().length);
      const rects = actions.map(a => a.getBoundingClientRect());
      const result = actions.length === 3 && rects.every(r => r.width >= 43.9 && r.height >= 43.9 && Math.abs(r.top - rects[0].top) < 1);
      content.style.width = ''; content.style.boxSizing = '';
      return result;
    })()`)).toBe(true);
    for (const width of [452, 365, 348, 239]) {
      expect(await evaluate(`(() => {
        const content = document.querySelector('h1').closest('.p-4');
        content.style.width = '${width}' + 'px';
        content.style.boxSizing = 'content-box';
        const row = content.firstElementChild;
        const profile = row.firstElementChild.getBoundingClientRect();
        const amount = row.lastElementChild.getBoundingClientRect();
        const bounds = row.getBoundingClientRect();
        const secondary = content.lastElementChild.firstElementChild;
        const lastAction = [...secondary.querySelectorAll('button,a')].filter(action => action.getClientRects().length > 0).at(-1);
        const aligned = Math.abs(amount.right - bounds.right) < 1
          && amount.left >= bounds.left
          && (${width} < 348 || Math.abs((amount.top + amount.bottom) / 2 - (profile.top + profile.bottom) / 2) < 1)
          && row.lastElementChild.textContent.includes('1,000,000.00')
          && Math.abs(lastAction.getBoundingClientRect().right - secondary.getBoundingClientRect().right) < 1
          && !content.textContent.includes('Friends since');
        content.style.width = '';
        content.style.boxSizing = '';
        return aligned;
      })()`)).toBe(true);
    }
    await wait("document.querySelector('[data-reminder-inbox]').getAttribute('aria-label').includes('1 received open')");
    for (const width of [320, 414, 429, 1024]) {
      await command('Emulation.setDeviceMetricsOverride', {width, height:900, deviceScaleFactor:1, mobile:false});
      expect(await evaluate(`(() => {
        const content = document.querySelector('h1').closest('.p-4');
        const row = content.firstElementChild;
        const profile = row.firstElementChild.getBoundingClientRect();
        const amount = row.lastElementChild.getBoundingClientRect();
        const word = document.createRange();
        word.setStart(content.querySelector('h1').firstChild, 5); word.setEnd(content.querySelector('h1').firstChild, 11);
        return {width:${width}, contentWidth:content.clientWidth, scrollWidth:content.scrollWidth, cardWidth:content.parentElement.getBoundingClientRect().width,
          fits:content.scrollWidth <= content.clientWidth,
          aligned:${width} !== 429 || Math.abs(content.parentElement.getBoundingClientRect().width - 382) < 1
            && Math.abs(amount.top + amount.height / 2 - profile.top - profile.height / 2) < 1 && word.getClientRects().length === 1};
      })()`)).toMatchObject({fits:true,aligned:true});
    }
    for (const width of [239, 348, 576]) {
      expect(await evaluate(`(() => {
        const content = document.querySelector('h1').closest('.p-4');
        content.style.width = '${width}px'; content.style.boxSizing = 'content-box';
        const actions = [...content.querySelectorAll('button,a')].filter(a => a.getClientRects().length);
        const bounds = content.getBoundingClientRect();
        const labels = ['Reminders', 'Transfer Methods'].map(text => [...content.querySelectorAll('span')].find(s => s.textContent === text));
        const result = labels.every(label => (getComputedStyle(label).display !== 'none') === (${width} >= 576))
          && actions.every(action => { const r = action.getBoundingClientRect(); return r.width >= 43.9 && r.height >= 43.9 && r.left >= bounds.left && r.right <= bounds.right; })
          && content.scrollWidth <= content.clientWidth
          && content.querySelector('[aria-label="Transfer Methods"] svg').getAttribute('aria-hidden') === 'true'
          && content.querySelector('[data-reminder-inbox] span:last-child').textContent === '1';
        const evidence = { result, width: ${width}, overflow:[content.scrollWidth,content.clientWidth], bounds:bounds.toJSON(), labels: labels.map(label => getComputedStyle(label).display), actions: actions.map(action => ({text:action.textContent, rect:action.getBoundingClientRect().toJSON()})), count:content.querySelector('[data-reminder-inbox] span:last-child').textContent };
        content.style.width = ''; content.style.boxSizing = '';
        return evidence;
      })()`)).toMatchObject({result:true});
    }
    await wait("document.querySelector('[data-reminder-inbox]').getAttribute('aria-label').includes('1 received open')");
    expect(await evaluate(`(() => {
      const content = document.querySelector('h1').closest('.p-4');
      document.documentElement.style.fontSize = '200%';
      content.style.width = '348px'; content.style.boxSizing = 'content-box';
      const fits = content.scrollWidth <= content.clientWidth && [...content.querySelectorAll('button')]
        .filter(action => action.getClientRects().length).every(action => action.scrollWidth <= action.clientWidth);
      document.documentElement.style.fontSize = ''; content.style.width = ''; content.style.boxSizing = '';
      return fits;
    })()`)).toBe(true);
    await evaluate("document.querySelector('[data-reminder-inbox]').click()");
    await wait("!!document.querySelector('input[name=description]')");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Production draft");
    await command("Runtime.evaluate", { expression: "history.back()" });
    await wait("location.pathname === '/friends/friendship'");
    await evaluate("history.pushState({}, '', '/friends/second/reminders'); dispatchEvent(new PopStateEvent('popstate'))");
    await wait("!!document.querySelector('input[name=description]')");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("");
    await edit("Second friend draft");
    await evaluate("history.pushState({}, '', '/friends/friendship/reminders'); dispatchEvent(new PopStateEvent('popstate'))");
    await wait("document.querySelector('input[name=description]')?.value === 'Production draft'");
    await command("Page.reload");
    await wait("document.querySelector('input[name=description]')?.value === ''");
    for (const replacement of ["newer", "same", null]) {
      const submitted = "Submitted " + (replacement ?? "unchanged");
      const expected = replacement === "newer" ? "Newer draft" : replacement ? submitted : "";
      const expectedDate = replacement === "newer" ? "2026-07-07" : replacement ? "2026-07-06" : "";
      await edit(submitted);
      await edit("2026-07-06", "mealDate");
      await evaluate("window.mockHold = true; window.mockFail = false; window.release = undefined; window.mockCompleted = 0");
      await enter();
      await wait("typeof window.release === 'function' && document.querySelector('fieldset').disabled");
      await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent === 'Back to friend').click()");
      await wait("!!document.querySelector('[data-reminder-inbox]')");
      await evaluate("document.querySelector('[data-reminder-inbox]').click()");
      await wait("!!document.querySelector('input[name=description]')");
      if (replacement) {
        await edit("Temporary edit");
        await edit(expected);
        await edit(expectedDate, "mealDate");
      }
      await evaluate("window.release(); window.mockHold = false");
      await wait("window.mockCompleted === 1");
      await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent === 'Back to friend').click()");
      await wait("!!document.querySelector('[data-reminder-inbox]')");
      await evaluate("document.querySelector('[data-reminder-inbox]').click()");
      await wait("!!document.querySelector('input[name=description]')");
      expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(expected);
      expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe(expectedDate);
    }
    await evaluate("[...document.querySelectorAll('a')].find(a => a.textContent === 'Back to friend').click()");
    await wait("!!document.querySelector('[data-reminder-inbox]')");
    // Exercise real API data through the rendered card, not a second layout implementation.
    for (const balances of [{IDR:{netBalance:'0'}}, {IDR:{netBalance:'999999999999999'}}, {IDR:{netBalance:'1'},USD:{netBalance:'2'}}]) {
      await evaluate(`sessionStorage.setItem('mockFriendName', 'Alexandria Verylongunbrokenfamilynamewithmanyletters'); sessionStorage.setItem('mockBalances', ${JSON.stringify(JSON.stringify(balances))})`);
      await evaluate("document.querySelector('h1').textContent = ''");
      await command('Page.reload');
      await wait("document.querySelector('h1')?.textContent.includes('Alexandria') && !!document.querySelector('[data-reminder-inbox]')");
      expect(await evaluate(`(() => {
        const content = document.querySelector('h1').closest('.p-4');
        content.style.width = '239px'; content.style.boxSizing = 'content-box';
        const row = content.firstElementChild;
        const identity = row.firstElementChild.getBoundingClientRect();
        const balance = row.lastElementChild.getBoundingClientRect();
        const result = content.scrollWidth <= content.clientWidth && getComputedStyle(content.querySelector('h1')).fontSize === '24px'
          && (${Object.keys(balances).length} > 1 ? row.children.length === 1 : Math.abs(balance.right - row.getBoundingClientRect().right) < 1 && (balance.top >= identity.bottom || balance.left >= identity.right))
          && (${JSON.stringify(balances)}.IDR.netBalance !== '0' || row.textContent.includes('Settled up'));
        content.style.width = ''; content.style.boxSizing = '';
        return result;
      })()`)).toBe(true);
    }
    await evaluate("sessionStorage.removeItem('mockFriendName'); sessionStorage.removeItem('mockBalances')");
    await command('Page.reload');
    await wait("document.querySelector('h1')?.textContent === 'Test Friend'");
    await evaluate("history.pushState({}, '', '/friends/anonymous/reminders'); dispatchEvent(new PopStateEvent('popstate'))");
    await wait("document.body.textContent.includes('Reminders unavailable')");
    expect(await evaluate("window.mockCalls.some(c => c.path.includes('/friendships/anonymous/split-reminders'))")).toBe(false);
    expect(await evaluate("!!document.querySelector('form[aria-label=\"Send split reminder\"]')")).toBe(false);
    await evaluate("history.pushState({}, '', '/friends/anonymous'); dispatchEvent(new PopStateEvent('popstate'))");
    await wait("!!document.querySelector('h1') && document.body.textContent.includes('Anonymous')");
    expect(await evaluate("[...document.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === 'Transfer Methods' && b.getClientRects().length > 0)")).toBe(false);
    expect(await evaluate(`(() => {
      const buttons = [...document.querySelectorAll('button')];
      const link = buttons.find(b => b.textContent.trim() === 'Link to Real Profile');
      const share = buttons.find(b => b.textContent.trim() === 'Share');
      const record = buttons.find(b => b.textContent.trim() === 'Record Transaction');
      return link.getClientRects().length > 0 && share.getClientRects().length > 0
        && link.parentElement === share.parentElement
        && link.parentElement.parentElement === record.parentElement;
    })()`)).toBe(true);
    await command("Page.navigate", { url: `${server.resolvedUrls!.local[0]}scripts/__fixtures__/split-reminders.html?draft-isolation` });
    await wait("!![...document.querySelectorAll('button')].find(b => b.textContent === 'Switch profile')");
    await edit("Profile A draft");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch profile').click()");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("");
    await edit("Profile B draft");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch friend').click()");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch friend').click()");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Profile B draft");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch profile').click()");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Profile A draft");
    await enter();
    await wait("document.body.textContent.includes('Split reminder sent.')");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch profile').click()");
    await evaluate("[...document.querySelectorAll('button')].find(b => b.textContent === 'Switch profile').click()");
    expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("");
  } finally {
    socket?.close();
    browser?.kill();
    if (browser) await browser.exited;
    await server.close();
    await rm(profile, { recursive: true, force: true });
  }
}, 30000);
