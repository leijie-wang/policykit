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
} from "react-router-dom";
import { api } from "./api";
import { queryClient } from "./query";
import { useSession } from "./session";
import { Dashboard } from "./dashboard";
import { Members } from "./members";
import { Logs } from "./logs";
import { Settings } from "./settings";
import { PoliciesPage, PolicyPage } from "./pages/Policies";
import { Workbench } from "./pages/Workbench";
import { Actions, Connection, Onboarding } from "./pages/Community";

class PageBoundary extends Component<
  { children: ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error)
      return (
        <div className="workspace-page">
          <div className="notice error" role="alert">
            <h1>We couldn’t load this page</h1>
            <p>{this.state.error.message}</p>
            <button
              onClick={() => {
                queryClient.resetQueries();
                this.setState({ error: null });
              }}
            >
              Try again
            </button>
          </div>
        </div>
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
      <div className="workspace-page notice error" role="alert">
        The backend is unavailable. {session.error.message}
      </div>
    );
  if (!session.data?.authenticated) return <Navigate to="/login" replace />;
  return (
    <div className="workspace-shell">
      <aside className="workspace-sidebar">
        <Link className="workspace-brand" to="/">
          <span className="brand-mark">P</span> PolicyKit
        </Link>
        <div className="community-label">
          <small>YOUR COMMUNITY</small>
          <strong>{session.data.community?.name}</strong>
          {session.data.local_demo && (
            <span className="status-chip">Local playground</span>
          )}
        </div>
        <nav aria-label="Main navigation">
          {[
            ["/", "Overview"],
            ["/policies", "Policies"],
            ["/workbench", "Policy workbench"],
            ["/actions", "Propose action"],
            ["/members", "Members"],
            ["/logs", "Activity log"],
            ["/settings", "Settings"],
          ].map(([to, title]) => (
            <NavLink key={to} to={to} end={to === "/"}>
              {title}
            </NavLink>
          ))}
        </nav>
        <div className="workspace-account">
          <span>{session.data.user?.name}</span>
          <button
            className="text-button"
            disabled={signOut.isPending}
            onClick={() => signOut.mutate()}
          >
            Sign out
          </button>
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

function Login() {
  const session = useSession();
  const navigate = useNavigate();
  const login = useMutation({
    mutationFn: () => api("/api/app/session/demo", { method: "POST" }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["session"] });
      navigate("/");
    },
  });
  if (session.data?.authenticated) return <Navigate to="/" replace />;
  return (
    <main className="login-page">
      <section className="login-card">
        <div className="workspace-brand">
          <span className="brand-mark">P</span> PolicyKit
        </div>
        <p className="eyebrow">COMMUNITY GOVERNANCE</p>
        <h1>
          A place to shape
          <br />
          how your community works.
        </h1>
        <p>
          Explore policies, test your ideas, and see the decisions they produce.
        </p>
        {session.isPending ? (
          <p>Connecting…</p>
        ) : session.data?.local_demo ? (
          <>
            <button
              className="primary-button"
              disabled={login.isPending}
              onClick={() => login.mutate()}
            >
              {login.isPending ? "Opening…" : "Open local playground"}
            </button>
            <p className="muted">
              Sample members and policies. No live community connection.
            </p>
          </>
        ) : (
          <a
            className="primary-button"
            href="/authorize_platform?platform=slack&type=user"
          >
            Sign in with Slack
          </a>
        )}
        {!session.data?.local_demo && !session.isPending && (
          <p>
            <Link to="/connect">Connect a new community</Link>
          </p>
        )}
        {(session.error || login.error) && (
          <p className="notice error" role="alert">
            {(session.error || login.error)?.message}
          </p>
        )}
      </section>
    </main>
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
        <Route path="policies" element={<PoliciesPage />} />
        <Route path="policies/:policyId" element={<PolicyPage />} />
        <Route path="workbench" element={<Workbench />} />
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
