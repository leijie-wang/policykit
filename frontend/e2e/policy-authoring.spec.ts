import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { exampleDraft, exampleCode } from "../src/policy-authoring/example";
import type { AuthoringState } from "../src/policy-authoring/model";

const generatedCode = exampleCode + "\n# Generated and tested\n";

async function fixture(
  page: Page,
  { live = false, installed = false, failed = false, configuration = {} } = {},
) {
  let policy = {
    id: 501,
    name: "Message review",
    description: "Review messages",
    kind: "platform",
    configuration,
    runtime: "policykit-script-v2",
    is_active: installed,
    initialized: installed,
    script_code: exampleCode,
    authoring: installed ? null : exampleDraft(),
    handlers: { message_posted: ["review_message"] },
    store: {},
  };
  const calls: { path: string; data: Record<string, unknown> }[] = [];
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "POST")
      calls.push({ path, data: route.request().postDataJSON() });
    if (path === "/api/app/session")
      return route.fulfill({
        json: {
          authenticated: true,
          local_demo: false,
          csrf_token: "test",
          user: { id: 1, name: "Alex", is_admin: true },
          community: { id: 1, name: "Example community", platform: "slack" },
        },
      });
    if (path === "/api/app/agent/authoring/context")
      return route.fulfill({
        json: {
          community: {
            name: "Example community",
            platform: "slack",
            roles: ["Reviewers"],
            channels: [],
          },
          live_authoring: live,
          live_generation: live,
        },
      });
    if (path === "/api/app/agent/authoring/chat") {
      if (route.request().postDataJSON().message === "Fail")
        return route.fulfill({
          status: 503,
          json: { detail: "Assistant unavailable; your draft is unchanged." },
        });
      return route.fulfill({
        json: {
          reply: "Here is a message review policy. What would you change?",
          form: exampleDraft().form,
          show_form: true,
          show_matrix: true,
          options: [
            {
              label: "Change the flagged word",
              description: "Choose what should trigger a review",
            },
          ],
          matrix: {
            mechanisms: ["Word check", "Human review"],
            dimensions: ["Speed"],
            ratings: [[3], [1]],
            notes: ["Discuss the tradeoffs."],
          },
        },
      });
    }
    if (path === "/api/app/agent/authoring/flow")
      return route.fulfill({
        json: {
          flow: {
            purpose: "Review messages",
            lanes: [],
            values: [],
            standing: [],
            nodes: [
              {
                id: "start",
                type: "trigger",
                label: "A message is posted",
                source_blocks: ["start"],
                bindings: ["start.event"],
                dials: {},
              },
              {
                id: "check",
                type: "decide",
                label: "Check the message",
                source_blocks: ["check"],
                bindings: ["check.keyword"],
                dials: {},
              },
              {
                id: "reject",
                type: "act",
                label: "Reject the message",
                source_blocks: ["reject"],
                bindings: ["reject.outcome"],
                message: "Your message needs review.",
                dials: {},
              },
            ],
            edges: [
              ["start", "check", {}],
              ["check", "reject", {}],
              ["reject", "end", {}],
            ],
          },
        },
      });
    if (path === "/api/app/agent/authoring/generate")
      return route.fulfill({
        json: {
          valid: true,
          policy_text: "Review messages and record their outcomes.",
        },
      });
    if (path === "/api/app/agent/runs")
      return route.fulfill({
        status: 202,
        json: { id: "test-run", status: "queued", result: {} },
      });
    if (path === "/api/app/agent/runs/test-run")
      return route.fulfill({
        json: {
          id: "test-run",
          status: failed ? "failed" : "completed",
          community_name: "Example community",
          result: {
            runtime: "policykit-script-v2",
            script: generatedCode,
            error: failed ? "A scenario did not pass" : null,
            stages: {
              script: {
                status: "completed",
                output: { script: generatedCode },
              },
              report: { status: "completed", output: { all_passed: true } },
            },
          },
        },
      });
    if (path === "/api/app/agent/runs/test-run/install") {
      policy = {
        ...policy,
        initialized: true,
        is_active: true,
        script_code: generatedCode,
      };
      return route.fulfill({
        status: 201,
        json: { success: true, policy_id: 501 },
      });
    }
    if (path === "/api/app/policies" || path === "/api/app/policies/501") {
      if (route.request().method() !== "GET")
        policy = { ...policy, ...route.request().postDataJSON() };
      return route.fulfill({
        status: route.request().method() === "POST" ? 201 : 200,
        json: policy,
      });
    }
    return route.fulfill({
      status: 404,
      json: { detail: "Unexpected test route: " + path },
    });
  });
  return { calls, errors, getPolicy: () => policy };
}
const frame = (page: Page) =>
  page.frameLocator('iframe[title="Policy authoring"]');

test("original styles and panels are retained; opening and loading an example make no model calls", async ({
  page,
}, info) => {
  const f = await fixture(page, { live: true });
  await page.setViewportSize({ width: 1734, height: 1014 });
  await page.goto("/policies/new");
  const ui = frame(page);
  await expect(ui.locator("#header .logo")).toHaveText("Policy Agent");
  await expect(ui.locator("#send-btn")).toBeEnabled();
  await expect(ui.locator("#community-label")).toContainText(
    "Example community",
  );
  expect(
    await ui
      .locator("body")
      .evaluate((el) =>
        getComputedStyle(el).getPropertyValue("--primary").trim(),
      ),
  ).toBe("#2563eb");
  const retainedHTML = readFileSync(
    "public/policy-authoring/index.html",
    "utf8",
  );
  const sourceCSS = retainedHTML.match(/<style>([\s\S]*?)<\/style>/)![1];
  expect(await ui.locator("head style").first().textContent()).toBe(sourceCSS);
  await ui.getByRole("button", { name: "Load example" }).click();
  await expect(ui.locator(".flow-node")).toHaveCount(5);
  await expect(ui.locator("#summary-viewbar")).toBeVisible();
  await page.screenshot({
    path: info.outputPath("kevin-original-overview.png"),
    fullPage: true,
  });
  expect(f.calls.filter((c) => c.path.includes("/agent/"))).toHaveLength(0);
  expect(f.errors).toEqual([]);
});

test("conversation, original review and inline edits survive saving and reopening", async ({
  page,
}, info) => {
  const f = await fixture(page, { live: true });
  await page.goto("/policies/new");
  const ui = frame(page);
  await ui.locator("#user-input").fill("Review new messages");
  await ui.locator("#send-btn").click();
  await expect(ui.locator("#messages")).toContainText(
    "Here is a message review policy.",
  );
  await expect(ui.locator(".flow-node")).toHaveCount(3);
  await ui.getByRole("button", { name: /Review & approve/ }).click();
  await ui.locator(".rv-approve").click();
  const keyword = ui
    .locator(".fi-field")
    .filter({ hasText: "Flagged word" })
    .locator("input");
  await keyword.fill("scam");
  await keyword.blur();
  await ui.locator(".rv-approve").click();
  await ui
    .locator(".fi-message-input")
    .fill("Please ask a moderator to review your message.");
  await ui.locator(".fi-message-input").blur();
  await ui.locator(".rv-approve").click();
  await expect(ui.locator(".rv-done")).toBeVisible();
  await page.screenshot({
    path: info.outputPath("kevin-original-review.png"),
    fullPage: true,
  });
  await ui.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page).toHaveURL(/policies\/501\/edit$/);
  await page.reload();
  await expect(ui.locator(".rv-done")).toBeVisible();
  const state = f.getPolicy().authoring as AuthoringState;
  expect(state.messages).toHaveLength(2);
  expect(state.form.blocks.find((b) => b.id === "check")?.fields[0].value).toBe(
    "scam",
  );
  expect(
    (state.original?.messageEdits as Record<string, string>).reject,
  ).toContain("moderator");
  expect(f.calls.filter((c) => c.path.endsWith("/chat"))).toHaveLength(1);
  expect(f.calls.filter((c) => c.path.endsWith("/flow"))).toHaveLength(1);
  expect(f.errors).toEqual([]);
});

test("chat errors keep the draft and typed message; installed policies open on read-only code", async ({
  page,
}) => {
  const f = await fixture(page, { live: true, installed: true });
  await page.goto("/policies/501");
  // Code first: no assistant iframe, and the script is not editable.
  await expect(page.locator("iframe")).toHaveCount(0);
  const script = page.getByLabel("Script for Message review");
  await expect(script).toContainText("def setup(ctx)");
  await expect(script).toHaveAttribute("contenteditable", "false");
  await expect(
    page.getByRole("link", { name: "Edit with assistant" }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Propose removal" }),
  ).toBeVisible();
  await page.goto("/policies/new");
  const ui = frame(page);
  await ui.getByRole("button", { name: "Load example" }).click();
  await ui.locator("#user-input").fill("Fail");
  await ui.locator("#send-btn").click();
  await expect(ui.locator("#pk-status")).toContainText("Assistant unavailable");
  await expect(ui.locator("#user-input")).toHaveValue("Fail");
  await expect(ui.locator(".flow-node")).toHaveCount(5);
  expect(f.errors).toEqual([]);
});

test("generation is manual, queues once, and saving the tested draft does not install it", async ({
  page,
}) => {
  const f = await fixture(page, { live: true });
  await page.goto("/policies/new");
  const ui = frame(page);
  await ui.getByRole("button", { name: "Load example" }).click();
  await ui.locator('[data-view="blocks"]').click();
  await ui.locator("#summary-generate-btn").click();
  await expect(ui.locator("#name-modal-overlay")).toBeVisible();
  expect(f.calls.filter((c) => c.path.includes("/agent/"))).toHaveLength(0);
  await ui.locator("#name-modal-confirm").click();
  await expect(ui.locator("#code-modal-pre")).toContainText(
    "# Generated and tested",
  );
  await expect(ui.locator("#code-deploy-btn")).toBeEnabled();
  await expect(ui.locator("#pk-result-note")).toContainText("Not installed");
  expect(f.calls.filter((c) => c.path.endsWith("/generate"))).toHaveLength(1);
  expect(f.calls.filter((c) => c.path.endsWith("/runs"))).toHaveLength(1);
  await ui.locator("#code-close-btn").click();
  await ui.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page).toHaveURL(/policies\/501\/edit$/);
  expect(f.getPolicy().script_code).toBe(generatedCode);
  expect(f.calls.some((c) => c.path.endsWith("/install"))).toBe(false);
  expect(f.errors).toEqual([]);
});

test("generation preserves the saved draft configuration", async ({ page }) => {
  const f = await fixture(page, { live: true, configuration: { quorum: 3 } });
  await page.goto("/policies/501/edit");
  const ui = frame(page);
  await ui.locator('[data-view="blocks"]').click();
  await ui.locator("#summary-generate-btn").click();
  await ui.locator("#name-modal-confirm").click();
  await expect(ui.locator("#code-modal-pre")).toContainText("# Generated and tested");
  const request = f.calls.find((call) => call.path.endsWith("/runs"));
  expect(request?.data.configuration).toEqual({ quorum: 3 });
});

test("narrow layouts remain contained and a missing backend key disables live actions", async ({
  page,
}, info) => {
  const f = await fixture(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/workbench");
  const ui = frame(page);
  await expect(page).toHaveURL(/policies\/new$/);
  await expect(ui.locator("#send-btn")).toBeDisabled();
  await ui.getByRole("button", { name: "Load example" }).click();
  await ui.locator('[data-view="blocks"]').click();
  await expect(ui.locator("#summary-generate-btn")).toBeDisabled();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  expect(
    await ui
      .locator("body")
      .evaluate(() => document.documentElement.scrollWidth <= innerWidth),
  ).toBe(true);
  await page.screenshot({
    path: info.outputPath("kevin-original-mobile.png"),
    fullPage: true,
  });
  expect(f.calls.filter((c) => c.path.includes("/agent/"))).toHaveLength(0);
  expect(f.errors).toEqual([]);
});

test("installation requires an explicit click and opens the installed policy", async ({
  page,
}) => {
  const f = await fixture(page, { live: true });
  await page.goto("/policies/new");
  const ui = frame(page);
  await ui.getByRole("button", { name: "Load example" }).click();
  await ui.locator('[data-view="blocks"]').click();
  await ui.locator("#summary-generate-btn").click();
  await ui.locator("#name-modal-confirm").click();
  await expect(ui.locator("#code-modal-pre")).toContainText(
    "# Generated and tested",
  );
  expect(f.calls.some((c) => c.path.endsWith("/install"))).toBe(false);
  await expect(ui.locator("#code-deploy-btn")).toHaveText(
    "Install in Example community",
  );
  await ui.locator("#code-deploy-btn").click();
  // Installing lands on the code view, not back in the assistant.
  await expect(page).toHaveURL(/policies\/501$/);
  await expect(page.getByLabel("Script for Message review")).toBeVisible();
  expect(f.calls.filter((c) => c.path.endsWith("/install"))).toEqual([
    { path: "/api/app/agent/runs/test-run/install", data: { confirm: true } },
  ]);
  expect(f.getPolicy().initialized).toBe(true);
  expect(f.getPolicy().script_code).toBe(generatedCode);
  expect(f.errors).toEqual([]);
});

test("failed scenarios keep code reviewable and installation disabled", async ({
  page,
}) => {
  const f = await fixture(page, { live: true, failed: true });
  await page.goto("/policies/new");
  const ui = frame(page);
  await ui.getByRole("button", { name: "Load example" }).click();
  await ui.locator('[data-view="blocks"]').click();
  await ui.locator("#summary-generate-btn").click();
  await ui.locator("#name-modal-confirm").click();
  await expect(ui.locator("#code-modal-error")).toContainText(
    "A scenario did not pass",
  );
  await expect(ui.locator("#code-deploy-btn")).toBeDisabled();
  expect(f.calls.some((c) => c.path.endsWith("/install"))).toBe(false);
});

test("a draft opens on its code and links to the assistant", async ({
  page,
}) => {
  const f = await fixture(page, { live: true });
  await page.goto("/policies/501");
  const script = page.getByLabel("Script for Message review");
  await expect(script).toContainText("def setup(ctx)");
  // An editor, not a textarea: line-number gutter and tokenised spans.
  await expect(page.locator(".cm-gutters")).toBeVisible();
  await expect(page.locator(".cm-lineNumbers")).toBeVisible();
  await expect(script.locator("span").first()).toBeVisible();
  await expect(page.getByText("Draft", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Edit with assistant" }).click();
  await expect(page).toHaveURL(/policies\/501\/edit$/);
  await expect(frame(page).locator("#pk-policy-name")).toBeVisible();
  expect(f.errors).toEqual([]);
});
