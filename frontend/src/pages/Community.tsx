import {
  Input,
  TextArea,
} from "../react-aria-components-tailwind-starter/field";
import {
  Panel,
  SelectField,
  Badge,
  Page,
  Notice,
  PageHeading,
  AuthPage,
} from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { api } from "../api";
import { queryClient } from "../query";
import { useSession } from "../session";
type Role = {
  id: number;
  name: string;
  description: string;
  is_base_role: boolean;
  permissions: number[];
};
type RolesData = {
  roles: Role[];
  permissions: {
    id: number;
    name: string;
  }[];
};
export function RoleManager() {
  const roles = useQuery({
    queryKey: ["roles"],
    queryFn: () => api<RolesData>("/api/app/roles"),
  });
  const members = useQuery({
    queryKey: ["members", "/api/members"],
    queryFn: () =>
      api<{
        members: {
          id: number;
          name: string;
        }[];
      }>("/api/members"),
  });
  const [role, setRole] = useState<Partial<Role>>({
    name: "",
    description: "",
    permissions: [],
  });
  const [memberId, setMemberId] = useState("");
  const [roleId, setRoleId] = useState("");
  const [operation, setOperation] = useState("Add");
  const save = useMutation({
    mutationFn: (remove: boolean) =>
      api("/api/app/roles", {
        method: "POST",
        body: JSON.stringify({
          ...role,
          operation: remove ? "remove" : role.id ? "change" : "add",
        }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  const assign = useMutation({
    mutationFn: () =>
      api("/api/members", {
        method: "PUT",
        body: JSON.stringify({
          action: operation,
          role: Number(roleId),
          members: [Number(memberId)],
        }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  return (
    <div className="section-spacing">
      <div className="policy-detail-grid">
        <Panel>
          <h2>Community roles</h2>
          <SelectField
            aria-label="Role to edit"
            value={role.id || ""}
            onChange={(e) =>
              setRole(
                roles.data?.roles.find(
                  (item) => item.id === Number(e.target.value),
                ) || { name: "", description: "", permissions: [] },
              )
            }
          >
            <option value="">Create a role</option>
            {roles.data?.roles.map((item) => (
              <option value={item.id} key={item.id}>
                {item.name}
              </option>
            ))}
          </SelectField>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate(false);
            }}
          >
            <label htmlFor="role-name">Role name</label>
            <Input
              id="role-name"
              value={role.name || ""}
              onChange={(e) => setRole({ ...role, name: e.target.value })}
              required
            />
            <label htmlFor="role-description">Description</label>
            <TextArea
              id="role-description"
              value={role.description || ""}
              onChange={(e) =>
                setRole({ ...role, description: e.target.value })
              }
            />
            <details>
              <summary>Permissions ({role.permissions?.length || 0})</summary>
              <div className="permissions-list">
                {roles.data?.permissions.map((permission) => (
                  <label key={permission.id}>
                    <input
                      type="checkbox"
                      checked={
                        role.permissions?.includes(permission.id) || false
                      }
                      onChange={(e) =>
                        setRole({
                          ...role,
                          permissions: e.target.checked
                            ? [...(role.permissions || []), permission.id]
                            : role.permissions?.filter(
                                (id) => id !== permission.id,
                              ),
                        })
                      }
                    />{" "}
                    {permission.name}
                  </label>
                ))}
              </div>
            </details>
            <div className="button-row">
              <Button isDisabled={save.isPending} type="submit" variant="solid">
                Propose {role.id ? "role changes" : "new role"}
              </Button>
              {role.id && !role.is_base_role && (
                <Button
                  type="button"
                  isDisabled={save.isPending}
                  onPress={() => save.mutate(true)}
                  variant="outline"
                >
                  Propose removal
                </Button>
              )}
            </div>
          </form>
          {save.isSuccess && (
            <Notice role="status" tone="info">
              Role change proposed.
            </Notice>
          )}
          {(roles.error || save.error) && (
            <Notice role="alert" tone="error">
              {(roles.error || save.error)?.message}
            </Notice>
          )}
        </Panel>
        <Panel>
          <h2>Assign a role</h2>
          <p className="muted">
            Role changes follow the community’s approval process.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              assign.mutate();
            }}
          >
            <label htmlFor="assignment-member">Member</label>
            <SelectField
              id="assignment-member"
              value={memberId}
              onChange={(e) => setMemberId(e.target.value)}
              required
            >
              <option value="">Choose a member</option>
              {members.data?.members.map((member) => (
                <option key={member.id} value={member.id}>
                  {member.name}
                </option>
              ))}
            </SelectField>
            <label htmlFor="assignment-role">Role</label>
            <SelectField
              id="assignment-role"
              value={roleId}
              onChange={(e) => setRoleId(e.target.value)}
              required
            >
              <option value="">Choose a role</option>
              {roles.data?.roles.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </SelectField>
            <label htmlFor="assignment-operation">Change</label>
            <SelectField
              id="assignment-operation"
              value={operation}
              onChange={(e) => setOperation(e.target.value)}
            >
              <option>Add</option>
              <option>Remove</option>
            </SelectField>
            <Button
              className="actions-spacing"
              isDisabled={assign.isPending}
              type="submit"
              variant="solid"
            >
              Propose assignment
            </Button>
          </form>
          {assign.isSuccess && (
            <Notice role="status" tone="info">
              Assignment proposed.
            </Notice>
          )}
          {assign.error && (
            <Notice role="alert" tone="error">
              {assign.error.message}
            </Notice>
          )}
        </Panel>
      </div>
    </div>
  );
}
type Integration = {
  name: string;
  description: string;
  enabled: boolean;
  id: number | null;
  auth_type: string;
  schema: {
    properties?: Record<
      string,
      {
        type?: string;
        description?: string;
        title?: string;
      }
    >;
    required?: string[];
  };
};
export function IntegrationsPanel() {
  const catalog = useQuery({
    queryKey: ["integrations"],
    queryFn: () =>
      api<{
        integrations: Integration[];
        local_demo: boolean;
        can_add: boolean;
        can_remove: boolean;
      }>("/api/app/integrations"),
  });
  const [selected, setSelected] = useState<Integration | null>(null);
  const [config, setConfig] = useState<Record<string, string>>({});
  const change = useMutation({
    mutationFn: ({
      integration,
      remove,
    }: {
      integration: Integration;
      remove: boolean;
    }) => {
      const values = Object.fromEntries(
        Object.entries(config).map(([key, value]) => {
          const type = integration.schema.properties?.[key]?.type;
          return [
            key,
            ["array", "object", "boolean", "integer", "number"].includes(
              type || "",
            )
              ? JSON.parse(value)
              : value,
          ];
        }),
      );
      return api(`/api/app/integrations/${integration.name}`, {
        method: remove ? "DELETE" : "POST",
        body: JSON.stringify(
          remove ? { id: integration.id } : { config: values },
        ),
      });
    },
    onSuccess: () => {
      setSelected(null);
      setConfig({});
      queryClient.invalidateQueries({ queryKey: ["integrations"] });
    },
  });
  return (
    <div>
      <h2>Platform connections</h2>
      {catalog.data?.local_demo && (
        <Notice tone="info">
          The playground uses local events. Live platform connections are
          disabled here.
        </Notice>
      )}
      {catalog.isPending && <p>Loading integrations…</p>}
      {(catalog.error || change.error) && (
        <Notice role="alert" tone="error">
          {(catalog.error || change.error)?.message}
        </Notice>
      )}
      <div className="policy-grid">
        {catalog.data?.integrations.map((item) => (
          <Panel key={item.name}>
            <h2>{item.name}</h2>
            <p className="muted">
              {item.description || `Connect your ${item.name} community.`}
            </p>
            <Badge>{item.enabled ? "Connected" : "Not connected"}</Badge>
            {!catalog.data?.local_demo && (
              <div className="actions-spacing">
                {item.enabled ? (
                  <Button
                    isDisabled={!catalog.data?.can_remove || change.isPending}
                    onPress={() =>
                      change.mutate({ integration: item, remove: true })
                    }
                    type="button"
                    variant="outline"
                  >
                    Disconnect
                  </Button>
                ) : item.auth_type === "oauth" ? (
                  catalog.data?.can_add && (
                    <Button asChild variant="solid">
                      <a href={`/api/app/integrations/${item.name}`}>
                        Connect {item.name}
                      </a>
                    </Button>
                  )
                ) : (
                  <Button
                    isDisabled={!catalog.data?.can_add}
                    onPress={() => {
                      setSelected(item);
                      setConfig({});
                    }}
                    type="button"
                    variant="solid"
                  >
                    Configure
                  </Button>
                )}
              </div>
            )}
          </Panel>
        ))}
      </div>
      {selected && (
        <Panel className="section-spacing">
          <h2>Configure {selected.name}</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              change.mutate({ integration: selected, remove: false });
            }}
          >
            {Object.entries(selected.schema.properties || {}).map(
              ([key, field]) => (
                <div key={key}>
                  <label htmlFor={`config-${key}`}>
                    {field.title || key.replaceAll("_", " ")}
                  </label>
                  <Input
                    id={`config-${key}`}
                    required={selected.schema.required?.includes(key)}
                    type={
                      /secret|token|password|key/i.test(key)
                        ? "password"
                        : "text"
                    }
                    value={config[key] || ""}
                    onChange={(e) =>
                      setConfig({ ...config, [key]: e.target.value })
                    }
                  />
                  <p className="muted">
                    {field.description}
                    {["array", "object"].includes(field.type || "") &&
                      " Enter JSON."}
                  </p>
                </div>
              ),
            )}
            <div className="button-row">
              <Button
                isDisabled={change.isPending}
                type="submit"
                variant="solid"
              >
                Connect
              </Button>
              <Button
                type="button"
                onPress={() => setSelected(null)}
                variant="outline"
              >
                Cancel
              </Button>
            </div>
          </form>
        </Panel>
      )}
    </div>
  );
}
type Action = {
  platform: string;
  type: string;
  name: string;
  fields: {
    name: string;
    label: string;
    required: boolean;
    help_text: string;
  }[];
};
export function Actions() {
  const data = useQuery({
    queryKey: ["actions"],
    queryFn: () =>
      api<{
        actions: Action[];
        local_demo: boolean;
      }>("/api/app/actions"),
  });
  const [selected, setSelected] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const action = data.data?.actions.find((a) => a.type === selected);
  const submit = useMutation({
    mutationFn: () =>
      api(`/api/app/actions/${action?.platform}/${action?.type}`, {
        method: "POST",
        body: JSON.stringify(values),
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["data"] }),
  });
  return (
    <Page>
      <PageHeading
        title={<>Propose an action</>}
        description={<>Your community’s policies decide what happens next.</>}
        eyebrow={
          <>
            <p className="eyebrow">COMMUNITY DECISIONS</p>
          </>
        }
      />
      {data.data?.local_demo ? (
        <Notice tone="info">
          Try an event from a <Link to="/policies">sample policy</Link>. No live
          platform is connected to this playground.
        </Notice>
      ) : (
        <Panel>
          <label htmlFor="action-choice">Action</label>
          <SelectField
            id="action-choice"
            value={selected}
            onChange={(e) => {
              setSelected(e.target.value);
              setValues({});
            }}
          >
            <option value="">Choose an action</option>
            {data.data?.actions.map((item) => (
              <option value={item.type} key={item.type}>
                {item.platform} · {item.name}
              </option>
            ))}
          </SelectField>
          {action && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                submit.mutate();
              }}
            >
              {action.fields.map((field) => (
                <div key={field.name}>
                  <label htmlFor={`action-${field.name}`}>{field.label}</label>
                  <Input
                    id={`action-${field.name}`}
                    required={field.required}
                    value={values[field.name] || ""}
                    onChange={(e) =>
                      setValues({ ...values, [field.name]: e.target.value })
                    }
                  />
                  <p className="muted">{field.help_text}</p>
                </div>
              ))}
              <Button
                isDisabled={submit.isPending}
                type="submit"
                variant="solid"
              >
                Propose action
              </Button>
            </form>
          )}
        </Panel>
      )}
      {(data.error || submit.error) && (
        <Notice role="alert" tone="error">
          {(data.error || submit.error)?.message}
        </Notice>
      )}
      {submit.isSuccess && (
        <Notice role="status" tone="info">
          Action proposed.
        </Notice>
      )}
    </Page>
  );
}
export function Onboarding() {
  useSession();
  const navigate = useNavigate();
  const kits = useQuery({
    queryKey: ["starter-kits"],
    queryFn: () =>
      api<
        {
          id: string;
          name: string;
          description: string;
        }[]
      >("/api/app/onboarding"),
    retry: false,
  });
  const initialize = useMutation({
    mutationFn: (kit: string) =>
      api("/api/app/onboarding", {
        method: "POST",
        body: JSON.stringify({ kit }),
      }),
    onSuccess: () => navigate("/login"),
  });
  return (
    <main className="workspace-page">
      <PageHeading
        title="Set up your community"
        description="Choose an initial set of governance policies."
      />
      <div className="policy-grid section-spacing">
        {kits.data?.map((kit) => (
          <Panel key={kit.id}>
            <h2>{kit.name}</h2>
            <p>{kit.description}</p>
            <Button
              isDisabled={initialize.isPending}
              onPress={() => initialize.mutate(kit.id)}
              type="button"
              variant="solid"
            >
              Use this starter kit
            </Button>
          </Panel>
        ))}
      </div>
      {(kits.error || initialize.error) && (
        <Notice role="alert" tone="error">
          {(kits.error || initialize.error)?.message}
        </Notice>
      )}
    </main>
  );
}
export function Connection() {
  const { platform } = useParams();
  const [search] = useSearchParams();
  const session = useSession();
  const data = useQuery({
    queryKey: ["connection", platform],
    enabled: platform === "reddit" || platform === "discord",
    queryFn: () =>
      api<{
        choices: [string, string][];
      }>(`/api/app/connection/${platform}`),
  });
  if (!platform)
    return (
      <AuthPage>
        <h1>Connect your community</h1>
        <p>Choose its home platform to authorize PolicyKit.</p>
        <div className="button-row">
          <Button asChild variant="solid">
            <a href="/authorize_platform?platform=slack&type=app">
              Connect Slack
            </a>
          </Button>
          <Button asChild variant="outline">
            <a href="/authorize_platform?platform=discord&type=app">
              Connect Discord
            </a>
          </Button>
        </div>
        <Link to="/login">Return to sign in</Link>
      </AuthPage>
    );
  const action =
    platform === "reddit"
      ? "/reddit/init_community_reddit"
      : platform === "discord"
        ? "/discord/login_selected_guild"
        : "/discourse/request_key";
  return (
    <main className="workspace-page">
      <Panel>
        <h1>Connect {platform}</h1>
        <form method="post" action={action}>
          <input
            type="hidden"
            name="csrfmiddlewaretoken"
            value={session.data?.csrf_token || ""}
          />
          {platform === "discourse" ? (
            <>
              <input
                type="hidden"
                name="state"
                value={search.get("state") || "policykit_discourse_user_login"}
              />
              <label htmlFor="discourse-url">Community URL</label>
              <Input type="url" id="discourse-url" name="url" required />
            </>
          ) : (
            <>
              <label htmlFor="connection-choice">Community</label>
              <SelectField
                id="connection-choice"
                name={platform === "reddit" ? "subreddit" : "guild_id"}
                required
              >
                {data.data?.choices.map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </SelectField>
            </>
          )}
          <Button
            className="section-spacing"
            isDisabled={!session.data?.csrf_token}
            type="submit"
            variant="solid"
          >
            Continue
          </Button>
        </form>
        {data.error && (
          <Notice role="alert" tone="error">
            {data.error.message}
          </Notice>
        )}
      </Panel>
    </main>
  );
}
