import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.route("**/api/app/session", (route) =>
    route.fulfill({
      json: {
        authenticated: false,
        local_demo: false,
        csrf_token: "test-only",
      },
    }),
  );
});

test("an unconnected workspace has a visible explanation and installation action", async ({
  page,
}) => {
  await page.goto("/login?error=slack_plugin_not_installed");
  await expect(page.getByRole("alert")).toContainText(
    "not connected to this PolicyKit instance",
  );
  await expect(
    page.getByRole("link", { name: "Connect Slack", exact: true }),
  ).toHaveAttribute("href", "/authorize_platform/?platform=slack&type=app");
  await expect(
    page.getByRole("link", { name: "Sign in with Slack", exact: true }),
  ).toHaveAttribute("href", "/authorize_platform/?platform=slack&type=user");
});

test("old and unknown failure URLs explain recovery without displaying arbitrary values", async ({
  page,
}) => {
  for (const code of ["login_failed", "__proto__"]) {
    await page.goto(`/login?error=${code}`);
    await expect(page.getByRole("alert")).toContainText(
      "We couldn’t sign you in",
    );
    await expect(
      page.getByRole("link", { name: "Connect Slack", exact: true }),
    ).toBeVisible();
  }
});

test("sign-in and connect share the original split layout and Slack button", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1931, height: 1280 });
  await page.goto("/login");
  await expect(
    page.getByRole("heading", { name: "Sign in", exact: true }),
  ).toBeVisible();
  const button = page.getByRole("link", { name: "Sign in with Slack" });
  await expect(button).toHaveCSS("background-color", "rgb(74, 21, 75)");
  await expect(page.locator(".auth-gradient")).toBeVisible();
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("signin.png"),
  });
  await page.getByRole("link", { name: "Connect", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Connect", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Connect with Slack" }),
  ).toHaveAttribute("href", "/authorize_platform/?platform=slack&type=app");
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("connect.png"),
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
