import { TextArea } from "../react-aria-components-tailwind-starter/field";
import {
  Page,
  Badge,
  Panel,
  PageHeading,
  Notice,
} from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api, type PolicyRecord } from "../api";
import { useSession } from "../session";
import { queryClient } from "../query";
export function PoliciesPage() {
  const { data, isPending, error } = useQuery({
    queryKey: ["policies"],
    queryFn: () => api<PolicyRecord[]>("/api/app/policies"),
  });
  return (
    <Page>
      <PageHeading
        title={<>Policies</>}
        description={<>Review what’s running and explore how it behaves.</>}
        eyebrow={
          <>
            <p className="eyebrow">COMMUNITY RULES</p>
          </>
        }
        actions={
          <>
            <Button asChild variant="solid">
              <Link to="/workbench">Open workbench</Link>
            </Button>
          </>
        }
      />
      {isPending && <p>Loading policies…</p>}
      {error && (
        <Notice role="alert" tone="error">
          {error.message}
        </Notice>
      )}
      <div className="policy-grid">
        {data?.map((policy) => (
          <Panel key={policy.id} asChild className="policy-card">
            <Link to={`/policies/${policy.id}`}>
              <Badge
                className={`status-chip ${policy.is_active ? "" : "inactive"}`}
              >
                {policy.is_active ? "Active" : "Inactive"}
              </Badge>
              <h2>{policy.name}</h2>
              <p>{policy.description || "No description yet."}</p>
              <div className="card-foot">
                <span>
                  {policy.runtime === "staged"
                    ? "Staged policy"
                    : "Script policy"}
                </span>
                <span aria-hidden>View policy →</span>
              </div>
            </Link>
          </Panel>
        ))}
      </div>
      {data?.length === 0 && (
        <Notice tone="info">This community has no policies yet.</Notice>
      )}
    </Page>
  );
}
type Replay = {
  status: string;
  messages: {
    text: string;
    channel: string;
  }[];
  actions: unknown[];
  store: Record<string, unknown>;
  proposal_id: number;
};
export function PolicyPage() {
  const { policyId } = useParams();
  const session = useSession().data;
  const [message, setMessage] = useState("report: an example issue");
  const [submitted, setSubmitted] = useState(false);
  const policy = useQuery({
    queryKey: ["policy", policyId],
    queryFn: () => api<PolicyRecord>(`/api/app/policies/${policyId}`),
  });
  const lifecycle = useMutation({
    mutationFn: (operation: string) =>
      api(`/api/app/policies/${policyId}/lifecycle`, {
        method: "POST",
        body: JSON.stringify({ operation }),
      }),
    onSuccess: () => {
      setSubmitted(true);
      queryClient.invalidateQueries();
    },
  });
  const replay = useMutation({
    mutationFn: () =>
      api<Replay>("/api/app/demo/events", {
        method: "POST",
        body: JSON.stringify({ policy_id: Number(policyId), text: message }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["policy", policyId] });
      queryClient.invalidateQueries({ queryKey: ["data"] });
      queryClient.invalidateQueries({ queryKey: ["logs"] });
    },
  });
  if (policy.isPending)
    return <p className="workspace-page">Loading policy…</p>;
  if (policy.error || !policy.data)
    return (
      <Notice role="alert" tone="error" className="workspace-page">
        {policy.error?.message || "Policy not found"}
      </Notice>
    );
  const data = policy.data;
  return (
    <Page>
      <Link className="back-link" to="/policies">
        ← All policies
      </Link>
      <PageHeading
        title={<>{data.name}</>}
        description={<>{data.description}</>}
        eyebrow={
          <>
            <Badge
              className={`status-chip ${data.is_active ? "" : "inactive"}`}
            >
              {data.is_active ? "Active" : "Inactive"}
            </Badge>
          </>
        }
        actions={
          <>
            <Button
              isDisabled={lifecycle.isPending}
              onPress={() =>
                lifecycle.mutate(data.is_active ? "remove" : "recover")
              }
              type="button"
              variant="outline"
            >
              Propose {data.is_active ? "removal" : "recovery"}
            </Button>
          </>
        }
      />
      {submitted && (
        <Notice role="status" tone="info">
          Change proposed through your community’s governance process.
        </Notice>
      )}
      {lifecycle.error && (
        <Notice role="alert" tone="error">
          {lifecycle.error.message}
        </Notice>
      )}
      <div className="policy-detail-grid">
        <Panel>
          <h2>Policy code</h2>
          {data.script_code !== undefined ? (
            <pre className="code-view">
              <code>{data.script_code}</code>
            </pre>
          ) : (
            Object.entries(data.code_blocks || {}).map(([stage, code]) => (
              <div key={stage}>
                <h3>{stage}</h3>
                <pre className="code-view">
                  <code>{code}</code>
                </pre>
              </div>
            ))
          )}
        </Panel>
        <div className="panel-stack">
          {data.handlers && (
            <Panel>
              <h2>Listening for</h2>
              {Object.keys(data.handlers).map((event) => (
                <span className="event-chip" key={event}>
                  {event}
                </span>
              ))}
            </Panel>
          )}
          {session?.local_demo &&
            session.user?.is_admin &&
            data.runtime !== "staged" && (
              <Panel>
                <h2>Try a local message</h2>
                <p className="muted">
                  Replay an event against this policy. Responses stay in this
                  playground.
                </p>
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    replay.mutate();
                  }}
                >
                  <label htmlFor="replay-message">Message</label>
                  <TextArea
                    id="replay-message"
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    required
                  />
                  <Button
                    isDisabled={!data.is_active || replay.isPending}
                    type="submit"
                    variant="solid"
                  >
                    {replay.isPending ? "Running…" : "Replay message"}
                  </Button>
                </form>
                {replay.error && (
                  <Notice role="alert" tone="error">
                    {replay.error.message}
                  </Notice>
                )}
                {replay.data && (
                  <div className="replay-result" role="status">
                    <strong>Decision: {replay.data.status}</strong>
                    {replay.data.messages.map((message, index) => (
                      <blockquote key={index}>{message.text}</blockquote>
                    ))}
                    <p className="muted">
                      Recorded as proposal #{replay.data.proposal_id}
                    </p>
                  </div>
                )}
              </Panel>
            )}
          {data.store && (
            <Panel>
              <h2>Saved state</h2>
              <pre className="json-view">
                {JSON.stringify(data.store, null, 2)}
              </pre>
            </Panel>
          )}
        </div>
      </div>
    </Page>
  );
}
