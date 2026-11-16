import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { api, type PolicyRecord } from "../api";
import { queryClient } from "../query";
import { useSession } from "../session";
import {
  Notice,
  Page,
  PageHeading,
  Panel,
  SelectField,
} from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import {
  Input,
  TextArea,
} from "../react-aria-components-tailwind-starter/field";

function PolicyForm({ policy, kind }: { policy?: PolicyRecord; kind: string }) {
  const navigate = useNavigate();
  const [name, setName] = useState(policy?.name || "");
  const [description, setDescription] = useState(policy?.description || "");
  const [scope, setScope] = useState(policy?.kind || kind);
  const [code, setCode] = useState(
    policy?.script_code ||
      "def setup(ctx):\n    # Register your event handlers here.\n    pass\n",
  );
  const save = useMutation({
    mutationFn: () =>
      api<PolicyRecord>(
        policy ? `/api/app/policies/${policy.id}` : "/api/app/policies",
        {
          method: policy ? "PUT" : "POST",
          body: JSON.stringify({
            name,
            description,
            kind: scope,
            script_code: code,
          }),
        },
      ),
    onSuccess: async (result) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["data"] }),
        queryClient.invalidateQueries({ queryKey: ["policies"] }),
        queryClient.invalidateQueries({
          queryKey: ["policy", String(result.id)],
        }),
      ]);
      navigate(`/policies/${result.id}`);
    },
  });
  return (
    <Panel className="policy-editor">
      <form
        className="form-stack"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutate();
        }}
      >
        <label htmlFor="policy-name">Name</label>
        <Input
          id="policy-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
          maxLength={100}
        />
        <label htmlFor="policy-description">Description</label>
        <TextArea
          id="policy-description"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={3}
          maxLength={10000}
        />
        <label htmlFor="policy-kind">Policy type</label>
        <SelectField
          id="policy-kind"
          value={scope}
          onChange={(e) => setScope(e.target.value)}
        >
          <option value="platform">Platform</option>
          <option value="constitution">Constitutional</option>
          <option value="trigger">Trigger</option>
        </SelectField>
        <label htmlFor="policy-code">Code</label>
        <TextArea
          id="policy-code"
          className="script-editor"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          rows={16}
          spellCheck={false}
          required
          maxLength={100000}
          aria-describedby="policy-draft-note"
        />
        <p id="policy-draft-note" className="muted">
          Saved as an inactive draft. Saving checks Python syntax; it does not
          run or install the script.
        </p>
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        <div className="button-row">
          <Button type="submit" isDisabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save draft"}
          </Button>
          <Button asChild variant="outline">
            <Link to={policy ? `/policies/${policy.id}` : "/"}>Cancel</Link>
          </Button>
        </div>
      </form>
    </Panel>
  );
}

export function PolicyEditor() {
  const { policyId } = useParams();
  const [search] = useSearchParams();
  const session = useSession();
  const policy = useQuery({
    queryKey: ["policy", policyId],
    enabled: !!policyId,
    queryFn: () => api<PolicyRecord>(`/api/app/policies/${policyId}`),
  });
  const kind =
    search.get("kind") === "constitution" ? "constitution" : "platform";
  return (
    <Page>
      <PageHeading
        title={policyId ? "Edit bot script policy" : "Add bot script policy"}
      />
      {!session.data?.user?.is_admin ? (
        <Notice>
          Community administrator access is required to save a draft.
        </Notice>
      ) : policyId && policy.isPending ? (
        <p>Loading policy…</p>
      ) : policy.error ? (
        <Notice tone="error">{policy.error.message}</Notice>
      ) : policy.data &&
        (policy.data.runtime === "staged" ||
          policy.data.initialized ||
          policy.data.is_active) ? (
        <Notice>
          Only an uninstalled bot-script draft can be edited here.
        </Notice>
      ) : (
        <PolicyForm key={policyId || "new"} policy={policy.data} kind={kind} />
      )}
    </Page>
  );
}
