import {
  Page,
  Badge,
  Notice,
  Brand,
  AuthPage,
  SlackButton,
} from "./components/ui/layout";
import { Button } from "./react-aria-components-tailwind-starter/button";
import { Component, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Link,
  NavLink,
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { api } from "./api";
import { queryClient } from "./query";
import { useSession } from "./session";
import { Dashboard } from "./dashboard";
import { Members } from "./members";
import { Logs } from "./logs";
import { Settings } from "./settings";
import { AuthoringPage } from "./policy-authoring/AuthoringPage";
import { PolicyView } from "./policy-authoring/PolicyView";
import { Workbench } from "./pages/Workbench";
import { Actions, Connection, Onboarding } from "./pages/Community";
import { Icon, type IconName } from "./components/ui/icon";
import slackLogo from "./assets/slack.svg";

const navigation: {
  to: string;
  label: string;
  icon: IconName;
  tools?: boolean;
}[] = [
  { to: "/", label: "Home", icon: "home" },
  { to: "/members", label: "Members", icon: "members" },
  { to: "/settings", label: "Settings", icon: "settings" },
  { to: "/logs", label: "Logs", icon: "logs" },
  {
    to: "/tools/scenarios",
    label: "Scenario tests",
    icon: "workbench",
    tools: true,
  },
  { to: "/actions", label: "Propose action", icon: "actions", tools: true },
];
class PageBoundary extends Component<
  {
    children: ReactNode;
  },
  {
    error: Error | null;
  }
> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error)
      return (
        <Page>
          <Notice role="alert" tone="error">
            <h1>We couldn’t load this page</h1>
            <p>{this.state.error.message}</p>
            <Button
              onPress={() => {
                queryClient.resetQueries();
                this.setState({ error: null });
              }}
              type="button"
              variant="outline"
            >
              Try again
            </Button>
          </Notice>
        </Page>
      );
    return this.props.children;
  }
}
function Shell() {
  const session = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const signOut = useMutation({
    mutationFn: () => api("/api/app/session/logout", { method: "POST" }),
    onSuccess: () => {
      queryClient.clear();
      navigate("/login");
    },
  });
  if (session.isPending)
    return <p className="workspace-page">Loading your community…</p>;
  if (session.error)
    return (
      <Notice role="alert" tone="error" className="workspace-page">
        The backend is unavailable. {session.error.message}
      </Notice>
    );
  if (!session.data?.authenticated) return <Navigate to="/login" replace />;
  return (
    <div className="workspace-shell">
      <aside className="workspace-sidebar">
        <Brand linked navigation />
        <nav aria-label="Main navigation">
          <div className="navigation-group">
            {navigation
              .filter((item) => !item.tools)
              .map(({ to, label, icon }) => (
                <NavLink key={to} to={to} end={to === "/"}>
                  <Icon name={icon} />
                  {label}
                </NavLink>
              ))}
          </div>
          <details
            className="navigation-tools"
            open={
              navigation.some(
                (item) => item.tools && location.pathname.startsWith(item.to),
              ) || undefined
            }
          >
            <summary>Policy tools</summary>
            <div className="navigation-group">
              {navigation
                .filter((item) => item.tools)
                .map(({ to, label, icon }) => (
                  <NavLink key={to} to={to}>
                    <Icon name={icon} />
                    {label}
                  </NavLink>
                ))}
            </div>
          </details>
        </nav>
        <div className="workspace-account">
          {session.data.community?.platform === "slack" && (
            <img src={slackLogo} width={18} height={18} alt="Slack" />
          )}
          <span className="account-community">
            {session.data.community?.name}
          </span>
          <span>{session.data.user?.name}</span>
          {session.data.local_demo && <Badge>Local playground</Badge>}
          <Button
            isDisabled={signOut.isPending}
            onPress={() => signOut.mutate()}
            type="button"
            variant="plain"
            isIconOnly
            aria-label="Sign out"
          >
            <Icon name="logout" />
          </Button>
          {signOut.error && <p role="alert">{signOut.error.message}</p>}
        </div>
      </aside>
      <main className="workspace-content">
        <PageBoundary key={location.pathname}>
          <Outlet />
        </PageBoundary>
      </main>
    </div>
  );
}
const authenticationErrors: Record<string, string> = {
  slack_plugin_not_installed:
    "That Slack workspace is not connected to this PolicyKit instance yet. Connect Slack first, then sign in.",
  slack_installer_is_not_admin:
    "A Slack workspace administrator needs to connect PolicyKit. Ask an administrator to complete the connection.",
  slack_wrong_community:
    "This Slack workspace is already linked to another community here. Sign in to that community to manage its connection.",
  slack_already_installed:
    "This community already has a Slack workspace connected. Sign in to manage its connection.",
  access_denied:
    "Slack authorization was cancelled. You can try again when you’re ready.",
  user_cancelled_authorize:
    "Slack authorization was cancelled. You can try again when you’re ready.",
  bad_redirect_uri:
    "Slack could not return to PolicyKit. The app’s OAuth redirect URL needs to match this site.",
  invalid_redirect_uri:
    "Slack could not return to PolicyKit. The app’s OAuth redirect URL needs to match this site.",
  invalid_scope:
    "The Slack app’s requested permissions need to be checked by the person running PolicyKit.",
  invalid_client_id:
    "The Slack app configuration needs to be checked by the person running PolicyKit.",
  bad_client_secret:
    "The Slack app configuration needs to be checked by the person running PolicyKit.",
};

function Login() {
  const session = useSession();
  const navigate = useNavigate();
  const [search] = useSearchParams();
  const errorCode = search.get("error");
  const errorMessage = errorCode ? authenticationErrors[errorCode] : undefined;
  const login = useMutation({
    mutationFn: () => api("/api/app/session/demo", { method: "POST" }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["session"] });
      navigate("/");
    },
  });
  if (session.data?.authenticated) return <Navigate to="/" replace />;
  return (
    <AuthPage>
      <h1>Sign in</h1>
      <p>Sign in to PolicyKit using your community's home base platform.</p>
      {errorCode && (
        <Notice role="alert" tone="error">
          {typeof errorMessage === "string"
            ? errorMessage
            : "We couldn’t sign you in. If this is your first visit, connect your Slack workspace before signing in. Otherwise, try signing in again."}
          <div>
            <Button asChild variant="link">
              <a href="/authorize_platform/?platform=slack&type=app">
                Connect Slack
              </a>
            </Button>
          </div>
        </Notice>
      )}
      {session.isPending ? (
        <p>Connecting…</p>
      ) : session.data?.local_demo ? (
        <>
          <Button
            isDisabled={login.isPending}
            onPress={() => login.mutate()}
            type="button"
            variant="solid"
          >
            {login.isPending ? "Opening…" : "Open local playground"}
          </Button>
          <p className="muted">
            Sample members and policies. No live community connection.
          </p>
        </>
      ) : (
        <>
          <SlackButton />
        </>
      )}
      {!session.data?.local_demo && !session.isPending && (
        <p className="auth-footer">
          Not connected to PolicyKit? <Link to="/connect">Connect</Link>
        </p>
      )}
      {(session.error || login.error) && (
        <Notice role="alert" tone="error">
          {(session.error || login.error)?.message}
        </Notice>
      )}
    </AuthPage>
  );
}
export function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/connect" element={<Connection />} />
      <Route path="/connect/:platform" element={<Connection />} />
      <Route path="/onboarding" element={<Onboarding />} />
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        <Route path="policies" element={<Navigate to="/" replace />} />
        <Route path="policies/new" element={<AuthoringPage />} />
        <Route path="policies/:policyId/edit" element={<AuthoringPage />} />
        <Route path="policies/:policyId" element={<PolicyView />} />
        <Route
          path="workbench"
          element={<Navigate to="/policies/new" replace />}
        />
        <Route path="tools/scenarios" element={<Workbench />} />
        <Route path="actions" element={<Actions />} />
        <Route path="members" element={<Members />} />
        <Route path="logs" element={<Logs />} />
        <Route path="settings" element={<Settings />} />
        <Route
          path="*"
          element={
            <div className="workspace-page">
              <h1>Page not found</h1>
              <Link to="/">Return to overview</Link>
            </div>
          }
        />
      </Route>
    </Routes>
  );
}
