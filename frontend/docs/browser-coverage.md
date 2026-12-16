# Browser coverage checklist

This checklist maps every old assertion at base `f7a6d74a58d38d8842e3670ba2a33f4f85ae023f` to Playwright for [CASH-41](https://youtrack.rleonb.com/issue/CASH-41). All replacements passed before removal of the old drivers.

## Replacement tests

| ID | File | Test name |
| --- | --- | --- |
| F | `tests/split-reminders.pw.ts` | keyboard send retains fields on errors, retries dates, guards duplicate sends and refreshes lists |
| D | `tests/split-reminders.pw.ts` | direct links, browser Back, friend isolation and reload clearing retain the right draft |
| R | `tests/split-reminders.pw.ts` | an older send preserves a newer / same / unchanged draft entry correctly |
| A | `tests/split-reminders.pw.ts` | anonymous friends can ask in chat but cannot open the inbox or transfer methods |
| P | `tests/split-reminders.pw.ts` | drafts stay isolated by profile and friend and clear after success |
| H | `tests/split-reminder-header.pw.ts` | friend card keeps aligned balances and usable actions at narrow widths and 200% text |
| L | `tests/split-reminder-header.pw.ts` | long unbroken name fits with balances (three balance cases) |
| O | `tests/optional-push.pw.ts` | absent key; empty key; configured new; configured existing; unsupported browser |
| V | `tests/responsive-headers.pw.ts` | dashboard / friends header fits at each width; reminder form fits each width/height |

## split-reminders.browser.test.ts

| Old assertion line and source | Replacement |
| --- | --- |
| 73: expect(await evaluate("document.querySelector('h1').textContent.trim()")).toBe("Test Friend"); | F |
| 74: expect(await evaluate("[...document.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === 'Transfer Methods' && b.getClientRects().length > 0)")).toBe(true); | F |
| 77: expect(await evaluate("document.activeElement.textContent")).toBe("Split reminders"); | F |
| 79: expect(await evaluate("window.calls.filter(call => call.path.endsWith('/split-reminders')).every(call => call.method === 'GET' && call.path.endsWith('/friendships/friendship/split-reminders'))")).toBe(true); | F |
| 80: expect(await evaluate("fetch('/friendships/friend/split-reminders').then(response => response.status)")).toBe(404); | F |
| 81: expect(await evaluate("fetch('/friendships/friend/split-reminders', {method: 'POST', body: '{}'}).then(response => response.status)")).toBe(404); | F |
| 83: expect(await evaluate("document.querySelector('label[for=split-description]').control.name")).toBe("description"); | F |
| 84: expect(await evaluate("document.querySelector('label[for=split-meal-date]').control.name")).toBe("mealDate"); | F |
| 89: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Lunch"); | F |
| 90: expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe("2026-07-04"); | F |
| 91: expect(await evaluate("document.querySelector('[role=alert]').textContent.length > 0")).toBe(true); | F |
| 92: expect(await evaluate("window.requests[0].data.mealDate")).toBe("2026-07-03T15:00:00.000Z"); | F |
| 93: expect(await evaluate("window.requests.every(request => !request.headers['idempotency-key'])")).toBe(true); | F |
| 98: expect(await evaluate("window.requests[1].data.mealDate")).toBe("2026-07-03T15:00:00.000Z"); | F |
| 99: expect(await evaluate("document.querySelector('[role=alert]').textContent")).toContain("This meal already has an open reminder."); | F |
| 101: expect(await evaluate("document.querySelector('[role=alert]').textContent")).toBe(""); | F |
| 104: expect(await evaluate("window.requests[2].data.description")).toBe("Lunch"); | F |
| 106: expect(await evaluate("document.querySelector('[role=alert]').textContent")).toBe(""); | F |
| 109: expect(await evaluate("window.requests[3].data.mealDate")).toBe("2026-07-05T07:00:00.000Z"); | F |
| 115: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Lunch   "); | F |
| 116: expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe("2026-07-05"); | F |
| 123: expect(await evaluate("[...document.querySelectorAll('fieldset input, fieldset button')].every(control => control.matches(':disabled'))")).toBe(true); | F |
| 126: expect(await evaluate("window.requests.length")).toBe(5); | F |
| 129: expect(await evaluate("window.calls.filter(call => call.method === 'POST').map(call => call.path.slice(call.path.indexOf('/friendships/')))")).toEqual( | F |
| 132: expect(await evaluate("window.calls.filter(call => call.method === 'GET' && call.path.endsWith('/split-reminders')).length")).toBeGreaterThan(reminderGetsBeforeSend); | F |
| 133: expect(await evaluate("window.calls.filter(call => call.method === 'GET' && call.path.endsWith('/split-reminders')).every(call => call.path.endsWith('/friendships/friendship/split-reminders'))")).toBe(true); | F |
| 134: expect(await evaluate("document.querySelector('time').dateTime")).toBe("2026-07-04T15:00:00.000Z"); | F |
| 135: expect(await evaluate("document.querySelector('time').textContent")).toBe("7/5/2026"); | F |
| 136: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(""); | F |
| 137: expect(await evaluate("document.body.textContent.includes('Split reminder sent.')")).toBe(true); | F |
| 138: expect(await evaluate("window.requests.every(request => !('idempotency-key' in request.headers))")).toBe(true); | F |
| 167: expect(await evaluate("location.pathname")).toBe("/friends/friendship/reminders"); | D |
| 174: expect(await evaluate((() => { | H |
| 185: expect(await evaluate((() => { | H |
| 209: expect(await evaluate((() => { | H |
| 223: expect(await evaluate((() => { | H |
| 240: expect(await evaluate((() => { | H |
| 251: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Production draft"); | D |
| 256: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(""); | D |
| 286: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(expected); | R |
| 287: expect(await evaluate("document.querySelector('input[name=mealDate]').value")).toBe(expectedDate); | R |
| 297: expect(await evaluate((() => { | L |
| 315: expect(await evaluate("window.mockCalls.some(c => c.path.includes('/friendships/anonymous/split-reminders'))")).toBe(false); | A |
| 316: expect(await evaluate("!!document.querySelector('form[aria-label=\"Send split reminder\"]')")).toBe(false); | A |
| 319: expect(await evaluate("[...document.querySelectorAll('button')].some(b => b.getAttribute('aria-label') === 'Transfer Methods' && b.getClientRects().length > 0)")).toBe(false); | A |
| 320: expect(await evaluate((() => { | A |
| 333: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(""); | P |
| 336: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(""); | P |
| 338: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Profile B draft"); | P |
| 340: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe("Profile A draft"); | P |
| 345: expect(await evaluate("document.querySelector('input[name=description]').value")).toBe(""); | P |

## push-notifications.browser.test.ts

| Old assertion line and source | Replacement |
| --- | --- |
| 103: expect(await evaluate("JSON.parse(document.querySelector('#push-state').textContent).isEnabled")).toBe(Boolean(key)); | O |
| 104: expect(await evaluate("document.body.textContent.includes('Push Notifications')")).toBe(Boolean(key)); | O |
| 105: expect(await evaluate("document.body.textContent.includes('not supported')")).toBe(false); | O |
| 106: expect(await evaluate("document.body.textContent.includes('Reset Password')")).toBe(true); | O |
| 111: expect(await evaluate("window.pushCalls")).toMatchObject({ permission: 1, subscriptionReads: 1, subscriptions: scenario === "existing" ? 0 : 1 }); | O |
| 112: expect(await evaluate("window.pushCalls.requests.filter(call => call.path.endsWith('/push/subscribe'))")).toEqual([ | O |
| 116: if (key) expect(await evaluate("[...document.querySelectorAll('button')].find(button => button.textContent === 'Enable').disabled")).toBe(true); | O |
| 119: expect(await evaluate("window.pushCalls")).toMatchObject({ permission: 0, subscriptionReads: 0, subscriptions: 0 }); | O |
| 120: expect(await evaluate("window.pushCalls.requests.some(call => call.path.endsWith('/push/subscribe'))")).toBe(false); | O |

## responsive-headers.browser.mjs

| Old assertion line and source | Replacement |
| --- | --- |
| 15: assert(port, 'Chrome did not start'); | V |
| 48: assert(metrics.scroll <= width, JSON.stringify({page,width,metrics})); | V |
| 49: if (!page) for (const count of Object.values(metrics.actions)) assert.equal(count, 1, JSON.stringify({page,width,metrics})); | V |
| 50: else { assert(metrics.avatar.every(size => Math.abs(size - 64) < 0.1)); assert(metrics.inbox[0] >= 43.9 && metrics.inbox[1] >= 43.9); } | V |
| 58: const scroll = await evalJS('document.documentElement.scrollWidth'); assert(scroll <= width, reminders ${width}x${height}: ${scroll}); | V |

## Case and fixture checks

| Retained case | Replacement |
| --- | --- |
| Dashboard/friend widths 320, 390, 644, 768, 1024, 1440 × 1072; long names; IDR/USD; 64px avatar; inbox ≥44px; one of each dashboard action | V |
| Sidebar hidden below 1024px and visible from 1024px; mobile action menu below 640px | V (explicit sidebar check added) |
| Reminder widths 320, 644 × heights 1072, 400; no overflow | V (one form, send action and Back link also required) |
| Card widths 452, 365, 348, 239; viewport widths 320, 414, 429, 1024; 382px card at 429px; intact name word | H |
| Action/label widths 239, 348, 576; labels from 576px; hidden SVG; count 1; action size/alignment; 200% text | H |
| Zero IDR, 999999999999999 IDR, IDR/USD; long unbroken name; 24px heading; settled label | L |
| Heading focus after opening; inbox focus after Back link; GET/POST reject profile ID instead of friendship ID | F, D |
| Tokyo date; retry after Los Angeles change retains instant; edited date uses Los Angeles; success formats in Tokyo | F |
| Older send preserves newer values and same-value newer entry; unchanged submitted entry clears | R (three separate cases) |
| Reload clears draft; different friend/profile cannot read another draft; successful send clears saved entry | D, P |
| Disabled push hides controls; direct hook calls do not prompt/read/subscribe/call API; unsupported Enable disabled | O (all five cases) |
| Push POST body preserves endpoint and p256dh/auth keys; existing subscription avoids browser subscribe | O |
| Description validation, trimmed text and absent date | split-reminders.pw.ts: invalid descriptions do not send; valid trimmed descriptions can retry (added) |
| Old startup assertion and CDP exception guards | Playwright launch/test failure, without skip paths; HTML, trace and screenshot evidence |
| Anonymous meal messages: validation, dates, exact preview/payload, copy fallback, errors/retries, cancellation, keyboard focus, draft retention and stale feedback | `tests/split-reminders.pw.ts`: anonymous request, sharing, validation, calendar date and old clipboard tests |
| Registration leaves chat drafts unchanged; explicit linking opens a blank in-app form with duplicate checks; no anonymous reminder calls | `tests/split-reminders.pw.ts`: registration leaves the chat draft alone; explicit linking starts a blank in-app flow with duplicate checks |

## Runtime separation

- `.pw.ts` files belong to Playwright only. Bun does not discover that suffix; existing unit/component tests stay unchanged
- Each test gets a new browser context. Shared Vite servers contain no per-test browser state
- Only HTTP and browser push, time, sharing and clipboard boundaries use mocks. The app router, hooks, API client and rendered controls remain real
- Vite ignores local env files and exported Vite values. Fixed test values disable integrations and use `cashus-api.invalid`
- Known font/telemetry resources are blocked. Every other unmocked network request fails the test
- Classic scrollbars preserve the old 15px scrollbar assumption in the 429px card check
