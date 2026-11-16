import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, type PolicyRecord } from "../api";
import { queryClient } from "../query";
import { useSession } from "../session";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { TextArea } from "../react-aria-components-tailwind-starter/field";
import { Notice } from "../components/ui/layout";
export function Runtime({ policy }: { policy: PolicyRecord }) {
  const session = useSession().data;
  const [message, setMessage] = useState("report: an example issue");
  const lifecycle = useMutation({
    mutationFn: () =>
      api(`/api/app/policies/${policy.id}/lifecycle`, {
        method: "POST",
        body: JSON.stringify({
          operation: policy.is_active ? "remove" : "recover",
        }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  const replay = useMutation({
    mutationFn: () =>
      api<{
        status: string;
        messages: { text: string }[];
        proposal_id: number;
      }>("/api/app/demo/events", {
        method: "POST",
        body: JSON.stringify({ policy_id: policy.id, text: message }),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
  });
  const installed = policy.runtime === "staged" || policy.initialized;
  return (
    <section className="authoring-runtime">
      <h3>Policy details</h3>
      <p>
        {policy.kind === "constitution"
          ? "Constitutional"
          : policy.kind === "trigger"
            ? "Trigger"
            : "Platform"}{" "}
        · {policy.runtime === "staged" ? "Staged policy" : "Bot script policy"}
      </p>
      {installed && (
        <>
          <Button
            variant="outline"
            isDisabled={lifecycle.isPending}
            onPress={() => lifecycle.mutate()}
          >
            Propose {policy.is_active ? "removal" : "recovery"}
          </Button>
          {lifecycle.isSuccess && (
            <Notice role="status">
              Change proposed through your community’s governance process.
            </Notice>
          )}
          {lifecycle.error && (
            <Notice role="alert" tone="error">
              {lifecycle.error.message}
            </Notice>
          )}
          {policy.handlers && (
            <>
              <h4>Listening for</h4>
              <p>
                {Object.keys(policy.handlers).join(", ") ||
                  "No registered events"}
              </p>
            </>
          )}
          {policy.store && (
            <details>
              <summary>Saved state</summary>
              <pre className="json-view">
                {JSON.stringify(policy.store, null, 2)}
              </pre>
            </details>
          )}
        </>
      )}
      {session?.local_demo &&
        session.user?.is_admin &&
        policy.runtime !== "staged" && (
          <>
            <h3>Try a local message</h3>
            <p>
              Replay an event against this policy. Responses stay in this
              playground.
            </p>
            <form
              className="form-stack"
              onSubmit={(e) => {
                e.preventDefault();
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
                type="submit"
                isDisabled={!policy.is_active || replay.isPending}
              >
                Replay message
              </Button>
            </form>
            {replay.error && (
              <Notice role="alert" tone="error">
                {replay.error.message}
              </Notice>
            )}
            {replay.data && (
              <Notice role="status">
                <strong>Decision: {replay.data.status}</strong>
                {replay.data.messages.map((m, i) => (
                  <p key={i}>{m.text}</p>
                ))}
                <p>Recorded as proposal #{replay.data.proposal_id}</p>
              </Notice>
            )}
          </>
        )}
    </section>
  );
}
