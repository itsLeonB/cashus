import { test, expect } from "./fixtures";

test("friend card keeps aligned balances and usable actions at narrow widths and 200% text", async ({ page, servers }) => {
  await page.goto(servers.absent + "friends/friendship");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Test Friend");
  // Pin the fallback font: CI's wider system font changes the fixed-width wrap points.
  await page.addStyleTag({ content: 'body, .font-display { font-family: Arial, sans-serif; }' });
  await expect(page.locator("[data-reminder-inbox]")).toHaveAttribute("aria-label", /1 received open/);
  expect(await page.locator("h1").evaluate(heading => {
    const content = heading.closest<HTMLElement>(".p-4")!;
    content.style.width = "348px"; content.style.boxSizing = "content-box";
    const actions = [...content.querySelectorAll<HTMLElement>("button,a")].filter(action => action.getClientRects().length);
    const rects = actions.map(action => action.getBoundingClientRect());
    const result = actions.length === 3 && rects.every(rect => rect.width >= 43.9 && rect.height >= 43.9 && Math.abs(rect.top - rects[0].top) < 1);
    content.style.width = ""; content.style.boxSizing = "";
    return result;
  })).toBe(true);
  for (const width of [452, 365, 348, 239]) {
    expect(await page.locator("h1").evaluate((heading, width) => {
      const content = heading.closest<HTMLElement>(".p-4")!;
      content.style.width = `${width}px`; content.style.boxSizing = "content-box";
      const row = content.firstElementChild!;
      const profile = row.firstElementChild!.getBoundingClientRect();
      const amount = row.lastElementChild!.getBoundingClientRect();
      const bounds = row.getBoundingClientRect();
      const secondary = content.lastElementChild!.firstElementChild!;
      const lastAction = [...secondary.querySelectorAll("button,a")].filter(action => action.getClientRects().length).at(-1)!;
      const result = Math.abs(amount.right - bounds.right) < 1 && amount.left >= bounds.left
        && (width < 348 || Math.abs((amount.top + amount.bottom) / 2 - (profile.top + profile.bottom) / 2) < 1)
        && row.lastElementChild!.textContent!.includes("1,000,000.00")
        && Math.abs(lastAction.getBoundingClientRect().right - secondary.getBoundingClientRect().right) < 1
        && !content.textContent!.includes("Friends since");
      content.style.width = ""; content.style.boxSizing = "";
      return result;
    }, width), `balance alignment at content width ${width}`).toBe(true);
  }
  for (const width of [320, 414, 429, 1024]) {
    await page.setViewportSize({ width, height: 900 });
    const metrics = await page.locator("h1").evaluate((heading, width) => {
      const content = heading.closest<HTMLElement>(".p-4")!;
      const row = content.firstElementChild!;
      const profile = row.firstElementChild!.getBoundingClientRect();
      const amount = row.lastElementChild!.getBoundingClientRect();
      const word = document.createRange();
      word.setStart(heading.firstChild!, 5); word.setEnd(heading.firstChild!, 11);
      return {
        cardWidth: content.parentElement!.getBoundingClientRect().width,
        centers: [amount.top + amount.height / 2, profile.top + profile.height / 2],
        wordRects: word.getClientRects().length,
        fits: content.scrollWidth <= content.clientWidth,
        aligned: width !== 429 || Math.abs(content.parentElement!.getBoundingClientRect().width - 382) < 1
          && Math.abs(amount.top + amount.height / 2 - profile.top - profile.height / 2) < 1 && word.getClientRects().length === 1,
      };
    }, width);
    expect(metrics, `viewport ${width}: ${JSON.stringify(metrics)}`).toMatchObject({ fits: true, aligned: true });
  }
  for (const width of [239, 348, 576]) {
    expect(await page.locator("h1").evaluate((heading, width) => {
      const content = heading.closest<HTMLElement>(".p-4")!;
      content.style.width = `${width}px`; content.style.boxSizing = "content-box";
      const actions = [...content.querySelectorAll("button,a")].filter(action => action.getClientRects().length);
      const bounds = content.getBoundingClientRect();
      const labels = ["Reminders", "Transfer Methods"].map(text => [...content.querySelectorAll("span")].find(span => span.textContent === text)!);
      const result = actions.length === 3 && labels.every(label => (getComputedStyle(label).display !== "none") === (width >= 576))
        && actions.every(action => { const rect = action.getBoundingClientRect(); return rect.width >= 43.9 && rect.height >= 43.9 && rect.left >= bounds.left && rect.right <= bounds.right; })
        && content.scrollWidth <= content.clientWidth
        && content.querySelector('[aria-label="Transfer Methods"] svg')!.getAttribute("aria-hidden") === "true"
        && content.querySelector('[data-reminder-inbox] span[aria-hidden="true"]')?.textContent === "";
      const evidence = { result, width, overflow: [content.scrollWidth, content.clientWidth], labels: labels.map(label => getComputedStyle(label).display), actions: actions.map(action => ({ text: action.textContent, width: action.getBoundingClientRect().width, height: action.getBoundingClientRect().height })) };
      content.style.width = ""; content.style.boxSizing = "";
      return evidence;
    }, width)).toMatchObject({ result: true });
  }
  expect(await page.locator("h1").evaluate(heading => {
    const content = heading.closest<HTMLElement>(".p-4")!;
    document.documentElement.style.fontSize = "200%";
    content.style.width = "348px"; content.style.boxSizing = "content-box";
    const fits = content.scrollWidth <= content.clientWidth && [...content.querySelectorAll("button")]
      .filter(action => action.getClientRects().length).every(action => action.scrollWidth <= action.clientWidth);
    document.documentElement.style.fontSize = ""; content.style.width = ""; content.style.boxSizing = "";
    return fits;
  })).toBe(true);
});

const balanceCases: Record<string, { netBalance: string }>[] = [
  { IDR: { netBalance: "0" } },
  { IDR: { netBalance: "999999999999999" } },
  { IDR: { netBalance: "1" }, USD: { netBalance: "2" } },
];
for (const balances of balanceCases) {
  test(`long unbroken name fits with balances ${JSON.stringify(balances)}`, async ({ page, servers, api }) => {
    api.name = "Alexandria Verylongunbrokenfamilynamewithmanyletters";
    api.balances = balances;
    await page.goto(servers.absent + "friends/friendship");
    await expect(page.locator("h1")).toContainText("Alexandria");
    await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
    expect(await page.locator("h1").evaluate((heading, balances) => {
      const content = heading.closest<HTMLElement>(".p-4")!;
      content.style.width = "239px"; content.style.boxSizing = "content-box";
      const row = content.firstElementChild!;
      const identity = row.firstElementChild!.getBoundingClientRect();
      const balance = row.lastElementChild!.getBoundingClientRect();
      const result = content.scrollWidth <= content.clientWidth && getComputedStyle(heading).fontSize === "24px"
        && (Object.keys(balances).length > 1 ? row.children.length === 1 : Math.abs(balance.right - row.getBoundingClientRect().right) < 1 && (balance.top >= identity.bottom || balance.left >= identity.right))
        && (balances.IDR.netBalance !== "0" || row.textContent!.includes("Settled up"));
      content.style.width = ""; content.style.boxSizing = "";
      return result;
    }, balances)).toBe(true);
  });
}
