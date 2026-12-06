import { test, expect } from "./fixtures";

for (const width of [320, 390, 644, 768, 1024, 1440]) {
  for (const route of ["dashboard", "friends/friendship"]) {
    test(`${route} fits at ${width}px with long names and multiple currencies`, async ({ page, servers, api }) => {
      api.longNames = true;
      api.name = "Alexandria Extremely Long Friend Name";
      api.balances = { IDR: { netBalance: "118642.86" }, USD: { netBalance: "118642.86" } };
      await page.setViewportSize({ width, height: 1072 });
      await page.goto(servers.absent + route);
      if (route === "dashboard") {
        await expect(page.getByText(/financial overview/)).toBeVisible();
        await expect(page.locator("main").getByText("IDR", { exact: true })).toBeVisible();
        await expect(page.locator("main").getByText("USD", { exact: true })).toBeVisible();
        if (width < 640) await page.getByRole("button", { name: "Open actions menu" }).click();
        for (const name of ["New Expense", "Record Transaction", "Add Friend"]) {
          await expect(page.locator("main").getByRole("button", { name, exact: true }).filter({ visible: true })).toHaveCount(1);
        }
      } else {
        await expect(page.locator("[data-reminder-inbox]")).toBeVisible();
        const avatar = await page.locator("main .rounded-full.h-16").boundingBox();
        expect(avatar).not.toBeNull();
        expect(avatar?.width).toBeCloseTo(64, 1);
        expect(avatar?.height).toBeCloseTo(64, 1);
        const inbox = await page.locator("[data-reminder-inbox]").boundingBox();
        expect(inbox?.width).toBeGreaterThanOrEqual(43.9);
        expect(inbox?.height).toBeGreaterThanOrEqual(43.9);
      }
      const sidebar = await page.locator("aside").boundingBox();
      expect(sidebar).not.toBeNull();
      if (width >= 1024) expect(sidebar?.x).toBe(0);
      else expect((sidebar?.x ?? 0) + (sidebar?.width ?? 0)).toBeLessThanOrEqual(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    });
  }
}
for (const width of [320, 644]) for (const height of [1072, 400]) {
  test(`reminder form fits ${width}x${height}`, async ({ page, servers }) => {
    await page.setViewportSize({ width, height });
    await page.goto(servers.absent + "friends/friendship/reminders");
    await expect(page.locator("input[name=description]")).toBeVisible();
    await expect(page.getByRole("form", { name: "Send split reminder" })).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Send split reminder", exact: true })).toHaveCount(1);
    await expect(page.getByRole("link", { name: "Back to friend" })).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
