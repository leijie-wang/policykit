import { expect, test } from "@playwright/test";

test("actual-runtime reports show assertions; older reports cannot install", async ({
  page,
}) => {
  const runs = [
    {
      id: "current",
      policy_text: "Connected runtime check",
      status: "completed",
      created_at: "2026-11-16T12:00:00Z",
      community_name: "Test community",
      result: {
        runtime: "policykit-script-v2",
        stages: {
          report: {
            status: "completed",
            output: {
              all_passed: true,
              scenarios: [
                {
                  name: "Matching message",
                  passed: true,
                  assertions: [{ type: "message_count", passed: true }],
                },
              ],
            },
          },
        },
      },
    },
    {
      id: "older",
      policy_text: "Older replica report",
      status: "completed",
      created_at: "2026-11-15T12:00:00Z",
      result: {
        stages: {
          report: {
            status: "completed",
            output: { summary: "2/2 scenarios passed" },
          },
        },
      },
    },
  ];
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/app/session")
      return route.fulfill({
        json: {
          authenticated: true,
          local_demo: false,
          csrf_token: "test",
          user: { id: 1, name: "Alex", is_admin: true },
          community: { id: 1, name: "Test community", platform: "slack" },
        },
      });
    if (path === "/api/app/agent/examples") return route.fulfill({ json: [] });
    if (path === "/api/app/agent/health")
      return route.fulfill({
        json: { source_available: true, live_generation: false },
      });
    if (path === "/api/app/agent/runs") return route.fulfill({ json: runs });
    const run = runs.find((item) => path === `/api/app/agent/runs/${item.id}`);
    if (run) return route.fulfill({ json: run });
    return route.fulfill({ status: 404, json: {} });
  });
  await page.goto("/tools/scenarios");
  await page.getByRole("button", { name: /Connected runtime check/ }).click();
  await page.getByRole("tab", { name: /^Report/ }).click();
  await expect(page.locator(".report-summary")).toHaveText(
    "1/1 scenarios passed",
  );
  await expect(page.locator(".stage-output .json-view")).toContainText(
    "message_count",
  );
  await expect(
    page.getByRole("button", { name: "Install tested policy" }),
  ).toBeEnabled();
  await page.getByRole("button", { name: /Older replica report/ }).click();
  await expect(page.locator(".report-summary")).toHaveText(
    "2/2 scenarios passed",
  );
  await expect(
    page.getByRole("button", { name: "Install tested policy" }),
  ).toHaveCount(0);
  await expect(page.getByText(/This is an older test report/)).toBeVisible();
});
