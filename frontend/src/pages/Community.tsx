import { Input } from "../react-aria-components-tailwind-starter/field";
import {
  Panel,
  SelectField,
  Page,
  Notice,
  PageHeading,
  AuthPage,
  SlackButton,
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
        <h1>Connect</h1>
        <p>Connect your community to PolicyKit using its home base platform.</p>
        <SlackButton connect />
        <p className="auth-footer">
          Already connected to PolicyKit? <Link to="/login">Sign in</Link>
        </p>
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
