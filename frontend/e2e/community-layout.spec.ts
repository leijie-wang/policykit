import { expect, test, type Page } from "@playwright/test";

// Browser-only fixtures: layout and dialog checks never touch a Slack workspace.
async function communityFixture(page: Page) {
  const documents = [
    { id: 1, name: "Testing PolicyKit", text: "Welcome to PolicyKit!" },
  ];
  const policies = [
    "Ranked voting for candidates",
    "Community reporting",
    "Test ping-pong",
    "Consensus vote in a core group",
    "Vote on community expenses",
    "Channel requests",
  ].map((name, index) => ({
    id: index + 1,
    name,
    description:
      "This policy lets community members discuss a proposal and vote together in a Slack channel.",
  }));
  const members = [
    "Alex Morgan",
    "Jordan Lee",
    "Sam Rivera",
    "Taylor Chen",
    "Casey Patel",
    "Drew Kim",
    "Robin Shaw",
    "Jamie Smith",
    "Quinn Liu",
    "Avery Brown",
    "Cameron Tran",
    "Morgan Reed",
    "Riley Park",
    "Skyler Lopez",
    "Ash Wilson",
  ].map((name, index) => ({ id: index + 1, name, avatar: "" }));
  let draft: Record<string, unknown> | null = null;
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/app/session")
      return route.fulfill({
        json: {
          authenticated: true,
          local_demo: false,
          csrf_token: "test-only",
          user: { id: 1, name: "Alex Morgan", is_admin: true },
          community: { id: 1, name: "Example community", platform: "slack" },
        },
      });
    if (path === "/api/app/agent/authoring/context")
      return route.fulfill({
        json: {
          community: {
            name: "Example community",
            platform: "slack",
            roles: ["Base User"],
            channels: [],
          },
          live_authoring: false,
          live_generation: false,
        },
      });
    if (path === "/api/dashboard")
      return route.fulfill({
        json: {
          name: "Example community",
          community_docs: documents,
          platform_policies: policies,
          constitution_policies: [],
          roles: [
            {
              id: 1,
              name: "Base User",
              description: "Can propose actions",
              number_of_members: 15,
            },
          ],
          runs: policies.map((policy, index) => ({
            id: `sample-run-${index + 1}`,
            is_preview: true,
            status: "completed",
            created_at: "2026-11-15T09:43:29Z",
            policy_id: null,
            policy_name: policy.name,
            revision: 1,
          })),
          action_requests: [],
        },
      });
    if (path === "/api/members")
      return route.fulfill({
        json: {
          members,
          roles: [
            {
              id: 1,
              name: "Base User",
              user_ids: members.map((member) => member.id),
            },
            { id: 2, name: "Integration Admin", user_ids: [1, 2] },
          ],
        },
      });
    if (path === "/api/logs")
      return route.fulfill({
        json: {
          logs: policies.map((policy, index) => ({
            id: index + 1,
            create_datetime: "2026-11-15T09:43:29Z",
            is_preview: true,
            level: 10,
            action: "Slack Join Conversation",
            policy: `Platform Policy: ${policy.name}`,
            msg: `Sample run ${100 + index} completed.`,
          })),
        },
      });
    if (path === "/api/app/roles")
      return route.fulfill({
        json: {
          roles: [
            {
              id: 1,
              name: "Base User",
              description: "Can propose actions",
              is_base_role: true,
              permissions: [],
            },
          ],
          permissions: [],
        },
      });
    if (path === "/api/app/integrations")
      return route.fulfill({
        json: {
          local_demo: false,
          can_add: true,
          can_remove: true,
          integrations: [
            {
              name: "slack",
              description: "",
              enabled: true,
              id: 1,
              auth_type: "oauth",
              schema: {},
            },
            {
              name: "loomio",
              description:
                "Loomio makes it easy for groups to collaborate and make decisions across time and space.",
              enabled: true,
              id: 2,
              auth_type: "oauth",
              schema: {},
            },
            {
              name: "sourcecred",
              description:
                "SourceCred is a tool for communities to measure and reward value creation.",
              enabled: true,
              id: 3,
              auth_type: "api",
              schema: {},
            },
            {
              name: "opencollective",
              description: "Connect your collective.",
              enabled: false,
              id: null,
              auth_type: "api",
              schema: {
                properties: { token: { type: "string", title: "Token" } },
                required: ["token"],
              },
            },
          ],
        },
      });
    if (path === "/api/app/policies" && route.request().method() === "POST") {
      draft = {
        ...route.request().postDataJSON(),
        id: 100,
        is_active: false,
        initialized: false,
        runtime: "policykit-script-v2",
        handlers: {},
        store: {},
      };
      return route.fulfill({ status: 201, json: draft });
    }
    if (path === "/api/app/policies/100") {
      if (route.request().method() === "PUT")
        draft = { ...draft, ...route.request().postDataJSON() };
      return route.fulfill({ json: draft });
    }
    if (path === "/api/community_doc") {
      const data = route.request().postDataJSON();
      if (route.request().method() === "POST")
        documents.push({ ...data, id: documents.length + 1 });
      else
        Object.assign(documents.find((document) => document.id === data.id)!, {
          name: data.name ?? documents[0].name,
          text: data.text ?? documents[0].text,
        });
      return route.fulfill({ json: { success: true } });
    }
    return route.fulfill({
      status: 404,
      json: { detail: `Unexpected test route: ${path}` },
    });
  });
}

test.beforeEach(async ({ page }) => communityFixture(page));

test("the four community pages share the original navigation, font and page structure", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1734, height: 1014 });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  for (const [path, title] of [
    ["/", "Home"],
    ["/members", "Members"],
    ["/settings", "Settings"],
    ["/logs", "Logs"],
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
      await expect(
        page
          .getByLabel("Community activity")
          .getByText("Sample", { exact: true }),
      ).toHaveCount(6);
    }
    await page.evaluate(() => document.fonts.ready);
    await expect(page.locator(".workspace-sidebar")).toHaveCSS(
      "background-color",
      "rgb(25, 31, 36)",
    );
    await expect(page.locator(".ui-icon").first()).not.toHaveCSS(
      "mask-image",
      "none",
    );
    await expect(
      page
        .getByRole("navigation", { name: "Main navigation" })
        .getByRole("link", { name: title, exact: true }),
    ).toHaveAttribute("aria-current", "page");
    await page.screenshot({
      animations: "disabled",
      path: info.outputPath(`${title.toLowerCase()}.png`),
    });
  }
  expect(errors).toEqual([]);
});

test("community documents use the same accessible modal for adding and editing", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1734, height: 1014 });
  await page.goto("/");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("heading", { name: "Add Community Document" }),
  ).toBeVisible();
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("document-modal.png"),
  });
  await dialog
    .getByLabel("Name", { exact: true })
    .fill("New community guideline");
  await dialog
    .getByLabel("Text", { exact: true })
    .fill("Discuss disagreements respectfully.");
  await dialog.getByRole("button", { name: "Add", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(
    page.getByRole("button", { name: "New community guideline", exact: true }),
  ).toBeVisible();
  await page.getByText("Welcome to PolicyKit!", { exact: true }).click();
  await dialog
    .getByLabel("Text", { exact: true })
    .fill("Updated guideline text.");
  await dialog.getByRole("button", { name: "Save", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(
    page.getByText("Updated guideline text.", { exact: true }),
  ).toBeVisible();
});

test("community pages fit a narrow screen and policy tools remain reachable", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ["/", "/members", "/settings", "/logs"]) {
    await page.goto(path);
    await expect(page.locator(".page-heading h1")).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
  }
  await page.getByText("Policy tools", { exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Scenario tests", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("mobile.png"),
  });
});

test("adding a bot policy uses the authoring interface and constitutional default", async ({
  page,
}, info) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Add constitutional policy" }).click();
  const authoring = page.frameLocator('iframe[title="Policy authoring"]');
  await authoring
    .getByRole("button", { name: "Policy details & code" })
    .click();
  await expect(page.getByLabel("Policy type")).toHaveValue("constitution");
  await page.getByLabel("Name", { exact: true }).fill("Review role changes");
  await page
    .getByLabel("Description")
    .fill("Require a review for role changes.");
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("policy-editor.png"),
  });
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(page).toHaveURL(/policies\/100\/edit$/);
  await expect(authoring.locator("#pk-policy-name")).toHaveText(
    "Review role changes",
  );
  await authoring
    .getByRole("button", { name: "Policy details & code" })
    .click();
  await expect(
    page.getByRole("button", { name: "Propose recovery" }),
  ).toHaveCount(0);
  await page
    .getByLabel("Name", { exact: true })
    .fill("Review membership changes");
  await page.getByRole("button", { name: "Save draft", exact: true }).click();
  await expect(authoring.locator("#pk-policy-name")).toHaveText(
    "Review membership changes",
  );
  await page.goto("/policies");
  await expect(
    page.getByRole("heading", { name: "Home", exact: true }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("navigation")
      .getByRole("link", { name: "Policies", exact: true }),
  ).toHaveCount(0);
  await expect(page.getByText("Can propose actions")).toHaveCount(0);
  await expect(page.locator(".metagovernance-panel")).toHaveCSS(
    "background-color",
    "rgb(248, 249, 250)",
  );
});

test("role editing and membership assignment are separate dialogs", async ({
  page,
}, info) => {
  await page.goto("/members");
  await page.getByRole("button", { name: "Manage roles" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel("Role name")).toBeVisible();
  await expect(dialog.getByLabel("Member", { exact: true })).toHaveCount(0);
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("manage-roles.png"),
  });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Assign a role" }).click();
  await expect(dialog.getByLabel("Member", { exact: true })).toBeVisible();
  await expect(dialog.getByLabel("Role name")).toHaveCount(0);
  await expect(dialog.getByLabel("Role", { exact: true })).toContainText(
    "Base User",
  );
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("assign-role.png"),
  });
});

test("integrations shows connected cards and a separate add dialog", async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 1734, height: 1014 });
  await page.goto("/settings");
  await page.getByRole("tab", { name: "Integrations" }).click();
  await expect(page.locator(".integration-card")).toHaveCount(3);
  await expect(page.getByText("opencollective", { exact: true })).toHaveCount(
    0,
  );
  await page.screenshot({
    animations: "disabled",
    path: info.outputPath("integrations.png"),
  });
  await page
    .getByRole("button", { name: "Add Integration", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Connect opencollective" }).click();
  await expect(dialog.getByLabel("Token", { exact: true })).toHaveAttribute(
    "type",
    "password",
  );
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Manage slack" }).click();
  await expect(dialog.getByText("Connected", { exact: true })).toBeVisible();
  await expect(
    dialog.getByRole("button", { name: "Disconnect slack" }),
  ).toBeVisible();
});
