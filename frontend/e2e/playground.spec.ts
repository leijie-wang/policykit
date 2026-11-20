import { expect, test, type Page } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Open local playground" }).click();
  await expect(
    page.getByRole("navigation", { name: "Main navigation" }),
  ).toBeVisible();
});

async function openPolicy(page: Page, name: string) {
  await page.goto("/");
  await page
    .locator(".dashboard-main")
    .getByRole("link", { name, exact: true })
    .click();
  await page
    .frameLocator('iframe[title="Policy authoring"]')
    .getByRole("button", { name: "Policy details & code" })
    .click();
}

async function replay(page: Page, message: string) {
  await page.getByLabel("Message", { exact: true }).fill(message);
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/app/demo/events") &&
      r.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Replay message" }).click();
  expect((await response).status()).toBe(200);
}

test("community pages load through the SPA and log out", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  for (const [path, title] of [
    ["/", "Home"],
    ["/members", "Members"],
    ["/actions", "Propose an action"],
    ["/settings", "Settings"],
  ]) {
    await page.goto(path);
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
    if (path === "/") {
      await expect(
        page.getByRole("heading", { name: "Policy runs", exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", {
          name: /Pending Proposals|Completed Proposals/,
        }),
      ).toHaveCount(0);
    }
  }
  await page.getByRole("tab", { name: "Integrations", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Integrations", exact: true }),
  ).toBeVisible();
  await page.goto("/logs");
  await expect(
    page.getByRole("heading", { name: "Logs", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Open local playground" }),
  ).toBeVisible();
  expect(errors).toEqual([]);
});

test("installed policies record runs and governed lifecycle changes", async ({
  page,
}) => {
  await openPolicy(page, "Message review");
  await replay(page, "spam offer");
  await expect(
    page.getByText("Execution: completed", { exact: true }),
  ).toBeVisible();
  await replay(page, "Hello from the browser test");
  await expect(
    page.getByText("Execution: completed", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".json-view").first()).not.toContainText(
    "Hello from the browser test",
  );
  await page.getByRole("button", { name: "Propose removal" }).click();
  try {
    await expect(
      page.getByRole("button", { name: "Replay message" }),
    ).toBeDisabled();
    await page.getByRole("button", { name: "Propose recovery" }).click();
    await expect(
      page.getByRole("button", { name: "Replay message" }),
    ).toBeEnabled();
  } finally {
    const recover = page.getByRole("button", { name: "Propose recovery" });
    if (await recover.isVisible()) await recover.click();
  }
  await openPolicy(page, "Report acknowledgements");
  await replay(page, "report: a local problem");
  await expect(
    page.getByText("Report received. Thank you.", { exact: true }),
  ).toBeVisible();
});

test("the coding agent tests every example, records failures and persists history", async ({
  page,
}) => {
  await page.goto("/tools/scenarios");
  await expect(
    page.getByRole("radio", { name: "Generate and test" }),
  ).toBeDisabled();
  const samples = page.getByLabel("Sample policy");
  const options = await samples
    .locator("option")
    .evaluateAll((nodes) =>
      nodes.map((node) => (node as HTMLOptionElement).value),
    );
  expect(options).toHaveLength(3);
  for (const sample of options) {
    await samples.selectOption(sample);
    await page
      .getByRole("button", { name: "Run scenarios", exact: true })
      .click();
    await expect(page.locator(".results-panel .status-chip")).toHaveText(
      "completed",
    );
    await page.getByRole("tab", { name: /^Report/ }).click();
    await expect(page.locator(".report-summary")).toHaveText(
      "2/2 scenarios passed",
    );
  }
  const description = `Browser failure check ${Date.now()}`;
  await page.getByLabel("What should happen?").fill(description);
  await page
    .getByLabel("Python script")
    .fill('def setup(ctx):\n    raise ValueError("deliberate test failure")\n');
  await page
    .getByRole("button", { name: "Run scenarios", exact: true })
    .click();
  await expect(page.locator(".results-panel .status-chip")).toHaveText(
    "failed",
  );
  await page.getByRole("tab", { name: /^Report/ }).click();
  await expect(page.locator(".report-summary")).toHaveText(
    "0/2 scenarios passed",
  );
  await page.reload();
  await page
    .locator(".run-list button")
    .filter({ hasText: description })
    .click();
  await page.getByRole("tab", { name: /^Report/ }).click();
  await expect(page.locator(".report-summary")).toHaveText(
    "0/2 scenarios passed",
  );
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
