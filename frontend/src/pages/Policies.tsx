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
    <div className="workspace-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">COMMUNITY RULES</p>
          <h1>Policies</h1>
          <p>Review what’s running and explore how it behaves.</p>
        </div>
        <Link className="primary-button" to="/workbench">
          Open workbench
        </Link>
      </div>
      {isPending && <p>Loading policies…</p>}
      {error && (
        <p role="alert" className="notice error">
          {error.message}
        </p>
      )}
      <div className="policy-grid">
        {data?.map((policy) => (
          <Link
            key={policy.id}
            className="policy-card"
            to={`/policies/${policy.id}`}
          >
            <span
              className={`status-chip ${policy.is_active ? "" : "inactive"}`}
            >
              {policy.is_active ? "Active" : "Inactive"}
            </span>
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
        ))}
      </div>
      {data?.length === 0 && (
        <p className="notice">This community has no policies yet.</p>
      )}
    </div>
  );
}

type Replay = {
  status: string;
  messages: { text: string; channel: string }[];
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
      <p className="workspace-page notice error" role="alert">
        {policy.error?.message || "Policy not found"}
      </p>
    );
  const data = policy.data;
  return (
    <div className="workspace-page">
      <Link className="back-link" to="/policies">
        ← All policies
      </Link>
      <div className="page-heading">
        <div>
          <span className={`status-chip ${data.is_active ? "" : "inactive"}`}>
            {data.is_active ? "Active" : "Inactive"}
          </span>
          <h1>{data.name}</h1>
          <p>{data.description}</p>
        </div>
        <button
          className="secondary-button"
          disabled={lifecycle.isPending}
          onClick={() =>
            lifecycle.mutate(data.is_active ? "remove" : "recover")
          }
        >
          Propose {data.is_active ? "removal" : "recovery"}
        </button>
      </div>
      {submitted && (
        <p role="status" className="notice">
          Change proposed through your community’s governance process.
        </p>
      )}
      {lifecycle.error && (
        <p role="alert" className="notice error">
          {lifecycle.error.message}
        </p>
      )}
      <div className="policy-detail-grid">
        <section className="panel">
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
        </section>
        <div className="panel-stack">
          {data.handlers && (
            <section className="panel">
              <h2>Listening for</h2>
              {Object.keys(data.handlers).map((event) => (
                <span className="event-chip" key={event}>
                  {event}
                </span>
              ))}
            </section>
          )}
          {session?.local_demo &&
            session.user?.is_admin &&
            data.runtime !== "staged" && (
              <section className="panel">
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
                  <textarea
                    id="replay-message"
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    required
                  />
                  <button
                    className="primary-button"
                    disabled={!data.is_active || replay.isPending}
                  >
                    {replay.isPending ? "Running…" : "Replay message"}
                  </button>
                </form>
                {replay.error && (
                  <p role="alert" className="notice error">
                    {replay.error.message}
                  </p>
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
              </section>
            )}
          {data.store && (
            <section className="panel">
              <h2>Saved state</h2>
              <pre className="json-view">
                {JSON.stringify(data.store, null, 2)}
              </pre>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
