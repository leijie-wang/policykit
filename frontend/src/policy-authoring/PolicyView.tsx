import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, type PolicyRecord } from "../api";
import { useSession } from "../session";
import {
  Badge,
  Notice,
  Page,
  PageHeading,
  Panel,
} from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { CodeEditor } from "../components/CodeEditor";
import { Runtime } from "./Runtime";
import "./authoring.css";

/**
 * An existing policy, shown code-first. The authoring assistant is for
 * writing a policy; once one exists, the script is the thing you came to
 * read -- and an installed policy cannot be edited here at all, because the
 * engine pins each revision.
 */
export function PolicyView() {
  const { policyId } = useParams();
  const session = useSession().data;
  const policy = useQuery({
    queryKey: ["policy", policyId],
    queryFn: () => api<PolicyRecord>(`/api/app/policies/${policyId}`),
  });

  if (policy.isPending) return <Page>Loading policy…</Page>;
  if (policy.error || !policy.data)
    return (
      <Page>
        <Notice tone="error" role="alert">
          {policy.error?.message || "Could not load this policy."}
        </Notice>
      </Page>
    );

  const p = policy.data;
  const editable = !!session?.user?.is_admin && !p.initialized && !p.is_active;
  const subscriptions = p.subscriptions || [];

  return (
    <Page className="policy-view">
      <PageHeading
        eyebrow={
          <Link to="/" className="policy-view-back">
            ← All policies
          </Link>
        }
        title={p.name}
        description={p.description || undefined}
        actions={
          <div className="policy-view-actions">
            {editable ? (
              <Button asChild variant="outline">
                <Link to={`/policies/${p.id}/edit`}>Edit with assistant</Link>
              </Button>
            ) : null}
          </div>
        }
      />
      <div className="policy-view-badges">
        <Badge>{p.is_active ? "Active" : "Inactive"}</Badge>
        <Badge>{p.initialized ? "Installed" : "Draft"}</Badge>
        <Badge>
          {p.kind === "constitution" ? "Constitutional" : "Platform"}
        </Badge>
        {p.revision ? <Badge>Revision {p.revision}</Badge> : null}
      </div>

      {p.needs_rewrite && (
        <Notice>
          This policy used the retired staged format. Its original source is
          archived; write and install a complete script before reactivating it.
        </Notice>
      )}

      <div className="policy-view-body">
        <Panel className="policy-view-code">
          <div className="panel-title">
            <h2>Script</h2>
            <span className="muted">
              {p.runtime} · read-only once installed
            </span>
          </div>
          {p.script_code ? (
            <CodeEditor
              value={p.script_code}
              readOnly
              label={`Script for ${p.name}`}
            />
          ) : (
            <p className="muted">This policy has no script yet.</p>
          )}
        </Panel>

        <div className="policy-view-side">
          <Panel>
            <h3>Listening for</h3>
            {subscriptions.length ? (
              <ul className="policy-view-subscriptions">
                {subscriptions.map((s, i) => (
                  <li key={i}>
                    <code>{s.event_type}</code> → <code>{s.handler}</code>
                    {s.conditions && Object.keys(s.conditions).length > 0 && (
                      <pre className="json-view">
                        {JSON.stringify(s.conditions, null, 2)}
                      </pre>
                    )}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">
                No active subscriptions. A policy registers these in{" "}
                <code>setup(ctx)</code> when it is installed.
              </p>
            )}
          </Panel>
          {p.configuration && Object.keys(p.configuration).length > 0 && (
            <Panel>
              <h3>Configuration</h3>
              <p className="muted">
                Read-only values the script reads from <code>ctx.config</code>,
                pinned to this revision.
              </p>
              <pre className="json-view">
                {JSON.stringify(p.configuration, null, 2)}
              </pre>
            </Panel>
          )}
          <Panel>
            <Runtime policy={p} />
          </Panel>
        </div>
      </div>
    </Page>
  );
}
