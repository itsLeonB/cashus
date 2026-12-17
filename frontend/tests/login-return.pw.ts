import type { Page } from "@playwright/test";
import { test, expect } from "./fixtures";

async function signIn(page: Page) {
  await page.getByRole("textbox", { name: "Email", exact: true }).fill("me@example.test");
  await page.getByLabel("Password", { exact: true }).fill("password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

for (const authState of ["anonymous", "expired"] as const) {
  test.describe(authState, () => {
    test.use({ authState });
    test("password login returns to the full requested path after a failed attempt", async ({ page, servers, api }) => {
      const target = "friends/friendship/reminders?source=chat&meal=lunch#open-reminders";
      await page.goto(servers.absent + target);
      await expect(page).toHaveURL(servers.absent + (authState === "expired" ? "login?expired=true" : "login"));
      api.loginFailure = true;
      await signIn(page);
      await expect(page.getByText("Login failed", { exact: true })).toBeVisible();
      await expect(page).toHaveURL(servers.absent + (authState === "expired" ? "login?expired=true" : "login"));
      api.loginFailure = false;
      await signIn(page);
      await expect(page).toHaveURL(servers.absent + target);
      await expect(page.getByRole("heading", { name: "Split reminders", exact: true })).toBeVisible();
    });
  });
}

test.describe("untrusted login destinations", () => {
  test.use({ authState: "anonymous" });
  for (const [name, from] of [
    ["default", undefined], ["external", "https://example.invalid/"],
    ["protocol-relative", "//example.invalid/"], ["backslash", "/\\example.invalid/"],
    ["malformed escape", "/friends/%zz"], ["non-string", { pathname: "/friends" }],
    ["control character", "/\n/example.invalid"],
  ] as const) {
    test(`${name} destination falls back to dashboard`, async ({ page, servers }) => {
      await page.goto(servers.absent + "login");
      await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
      // Browser history is untrusted input, including state restored from an old login page.
      await page.evaluate(from => history.replaceState({ ...history.state, usr: { from } }, ""), from);
      await page.reload();
      await signIn(page);
      await expect(page).toHaveURL(servers.absent + "dashboard");
    });
  }
});
