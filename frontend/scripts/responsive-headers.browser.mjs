import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createServer } from 'vite';

const profile = await mkdtemp(join(tmpdir(), 'cashus-responsive-'));
const server = await createServer({ server: { port: 0 } });
let browser, socket;
try {
  await server.listen();
  browser = Bun.spawn([Bun.which('google-chrome') || 'chromium', '--headless', '--no-sandbox', '--disable-gpu', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { stdout: 'ignore', stderr: 'ignore' });
  let port;
  for (let i = 0; i < 300; i++) { try { port = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; break; } catch { await Bun.sleep(50); } }
  assert(port, 'Chrome did not start');
  const targets = await (await fetch(`http://localhost:${port}/json`)).json();
  socket = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
  let id = 0; const pending = new Map();
  socket.onmessage = event => { const msg = JSON.parse(String(event.data)); if (msg.method === 'Runtime.exceptionThrown') console.error(JSON.stringify(msg.params)); pending.get(msg.id)?.(msg); pending.delete(msg.id); };
  const call = (method, params = {}) => new Promise((resolve, reject) => { const n = ++id; pending.set(n, msg => msg.error ? reject(Error(JSON.stringify(msg.error))) : resolve(msg.result)); socket.send(JSON.stringify({ id: n, method, params })); });
  const evalJS = async expression => { const r = await call('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }); if (r.exceptionDetails) throw Error(JSON.stringify(r.exceptionDetails)); return r.result.value; };
  const wait = async expression => { for (let i = 0; i < 150; i++) { if (await evalJS(expression)) return; await Bun.sleep(50); } throw Error(`Timeout ${expression}: ${await evalJS('document.body.innerText')}`); };
  await call('Page.enable'); await call('Runtime.enable');
  await call('Page.addScriptToEvaluateOnNewDocument', { source: `
    localStorage.setItem('csrfToken','fixture-only');
    const realFetch = window.fetch.bind(window);
    window.fetch = async (input, init = {}) => {
      const url = String(input); if (!url.includes('/api/v1/')) return realFetch(input, init);
      if ((init.method || 'GET') !== 'GET') throw Error('Unexpected mutation');
      const path = new URL(url).pathname;
      const balance = {netBalance:'118642.86',totalOwed:'118642.86',totalOwes:'0',transactionHistory:[]};
      let data = [];
      if (path.endsWith('/profile')) data = {id:'me',name:'Alexandria Extremely Long Name',email:'me@example.test',isOnboarded:true,homeCurrency:'IDR',currentSubscription:{limits:{uploads:{canUpload:true,daily:{limit:0},monthly:{limit:0}}}}};
      else if (path.endsWith('/friendships/friendship')) data = {friend:{profileId:'friend',name:'Alexandria Extremely Long Friend Name',type:'REAL',createdAt:'2026-01-01T00:00:00Z'},balancesPerCurrency:{IDR:balance,USD:balance}};
      else if (path.endsWith('/debts/summary')) data = {IDR:balance,USD:balance};
      else if (path.endsWith('/split-reminders')) data = [{id:'a',senderProfileId:'friend',status:'OPEN',description:'Dinner',mealDate:null}];
      return Response.json({data});
    };` });
  const results = [];
  for (const width of [320, 390, 644, 768, 1024, 1440]) for (const page of ['', 'friends/friendship']) {
    await call('Emulation.setDeviceMetricsOverride', { width, height: 1072, deviceScaleFactor: 1, mobile: false });
    await call('Page.navigate', { url: `${server.resolvedUrls.local[0]}${page || 'dashboard'}` });
    await wait(page ? "!!document.querySelector('[data-reminder-inbox]')" : "document.body?.innerText.includes('financial overview')");
    await Bun.sleep(250);
    if (!page && width < 640) { await evalJS("document.querySelector('[aria-label=\"Open actions menu\"]').click()"); await Bun.sleep(400); }
    const metrics = await evalJS(`(() => { const visible = e => !!(e.offsetWidth && e.offsetHeight); const names = ['New Expense','Record Transaction','Add Friend']; const main = document.querySelector('main'); const avatar = main.querySelector('.rounded-full.h-16'); const rect = avatar?.getBoundingClientRect(); return {scroll:document.documentElement.scrollWidth, viewport:innerWidth, avatar:rect && [rect.width,rect.height], actions:Object.fromEntries(names.map(n => [n,[...main.querySelectorAll('button')].filter(e => visible(e) && e.textContent.trim() === n).length])), inbox: (()=>{let r=main.querySelector('[data-reminder-inbox]')?.getBoundingClientRect(); return r && [r.width,r.height]})()}; })()`);
    assert(metrics.scroll <= width, JSON.stringify({page,width,metrics}));
    if (!page) for (const count of Object.values(metrics.actions)) assert.equal(count, 1, JSON.stringify({page,width,metrics}));
    else { assert(metrics.avatar.every(size => Math.abs(size - 64) < 0.1)); assert(metrics.inbox[0] >= 43.9 && metrics.inbox[1] >= 43.9); }
    if ([320,644].includes(width)) { const screenshot = await call('Page.captureScreenshot', { format:'png' }); await Bun.write(`/tmp/cashus-step2-${page ? 'friend' : 'dashboard'}-${width}.png`, Buffer.from(screenshot.data,'base64')); }
    results.push({page:page || 'dashboard', width, ...metrics});
  }
  for (const width of [320,644]) for (const height of [1072,400]) {
    await call('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    await call('Page.navigate',{url:`${server.resolvedUrls.local[0]}friends/friendship/reminders`});
    await wait("!!document.querySelector('input[name=description]')");
    const scroll = await evalJS('document.documentElement.scrollWidth'); assert(scroll <= width, `reminders ${width}x${height}: ${scroll}`);
    results.push({page:'reminders',width,height,scroll});
  }
  console.log(JSON.stringify(results));
} finally { socket?.close(); browser?.kill(); await server.close(); await rm(profile,{recursive:true,force:true}); }
