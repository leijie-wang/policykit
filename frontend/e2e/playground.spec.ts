import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: "Open local playground" }).click();
  await expect(
    page.getByRole("navigation", { name: "Main navigation" }),
  ).toBeVisible();
});

test("community pages load through the SPA and log out", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  for (const [path, title] of [
    ["/policies", "Policies"],
    ["/members", "Members"],
    ["/actions", "Propose an action"],
    ["/main/settings", "Settings"],
  ]) {
    await page.goto(path);
    await expect(
      page.getByRole("heading", { name: title, exact: true }),
    ).toBeVisible();
  }
  await page.getByRole("tab", { name: "Integrations", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Platform connections" }),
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

test("installed policies record decisions, state and governed lifecycle changes", async ({
  page,
}) => {
  await page.goto("/policies");
  await page
    .getByRole("link")
    .filter({
      has: page.getByRole("heading", { name: "Message review", exact: true }),
    })
    .click();
  await page.getByLabel("Message", { exact: true }).fill("spam offer");
  await page.getByRole("button", { name: "Replay message" }).click();
  await expect(
    page.getByText("Decision: failed", { exact: true }),
  ).toBeVisible();
  await page
    .getByLabel("Message", { exact: true })
    .fill("Hello from the browser test");
  await page.getByRole("button", { name: "Replay message" }).click();
  await expect(
    page.getByText("Decision: passed", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".json-view")).toContainText(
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
  await page.goto("/policies");
  await page
    .getByRole("link")
    .filter({
      has: page.getByRole("heading", {
        name: "Report acknowledgements",
        exact: true,
      }),
    })
    .click();
  await page.getByRole("button", { name: "Replay message" }).click();
  await expect(
    page.getByText("Report received. Thank you.", { exact: true }),
  ).toBeVisible();
});

test("Brian's pipeline runs both examples, records failures, and persists history", async ({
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
  expect(options).toHaveLength(2);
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
