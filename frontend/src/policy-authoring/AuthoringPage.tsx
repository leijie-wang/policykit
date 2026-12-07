import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, type PolicyRecord } from "../api";
import { queryClient } from "../query";
import { useSession } from "../session";
import { Notice, Page, SelectField } from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import {
  Input,
  TextArea,
} from "../react-aria-components-tailwind-starter/field";
import { Modal } from "../react-aria-components-tailwind-starter/modal";
import {
  Dialog,
  DialogBody,
  DialogCloseButton,
  DialogFooter,
  DialogHeader,
} from "../react-aria-components-tailwind-starter/dialog";
import { Runtime } from "./Runtime";
import { exampleCode, exampleDraft } from "./example";
import { emptyState } from "./model";
import "./authoring.css";
type Context = {
  community: {
    name: string;
    platform: string;
    roles: string[];
    channels: { id: string; name: string }[];
  };
  live_authoring: boolean;
  live_generation: boolean;
};
const blankCode =
  "def setup(ctx):\n    # Register your event handlers here.\n    pass\n";

function OriginalAuthoring({
  policy,
  kind,
  context,
}: {
  policy?: PolicyRecord;
  kind: string;
  context: Context;
}) {
  const session = useSession().data;
  const navigate = useNavigate();
  const iframe = useRef<HTMLIFrameElement>(null);
  const latest = useRef({
    state: policy?.authoring || emptyState(),
    name: policy?.name || "",
    description: policy?.description || "",
    code: policy?.script_code || blankCode,
    kind: policy?.kind || kind,
  });
  const [details, setDetails] = useState(false);
  const [ready, setReady] = useState(false);
  const [draft, setDraft] = useState(latest.current);
  const [reset, setReset] = useState(0);
  const readOnly =
    !session?.user?.is_admin ||
    (!!policy && (policy.initialized !== false || policy.is_active));
  function tell(type: string, values: Record<string, unknown> = {}) {
    iframe.current?.contentWindow?.postMessage(
      { source: "policykit-shell", type, ...values },
      window.location.origin,
    );
  }
  const save = useMutation({
    mutationFn: () => {
      const value = latest.current;
      return api<PolicyRecord>(
        policy ? `/api/app/policies/${policy.id}` : "/api/app/policies",
        {
          method: policy ? "PUT" : "POST",
          body: JSON.stringify({
            name: value.name,
            description: value.description,
            kind: value.kind,
            script_code: value.code,
            authoring: value.state,
            configuration: policy?.configuration || {},
            ...(policy?.capabilities
              ? { capabilities: policy.capabilities }
              : {}),
          }),
        },
      );
    },
    onSuccess: (result) => {
      queryClient.setQueryData(["policy", String(result.id)], result);
      queryClient.invalidateQueries({ queryKey: ["data"] });
      setDetails(false);
      tell("saved", { name: result.name });
      navigate(`/policies/${result.id}`, { replace: true });
    },
    onError: (error) => tell("error", { message: error.message }),
  });
  function initialize() {
    tell("initialize", {
      state: latest.current.state,
      name: latest.current.name,
      hasCode: !!policy,
      context,
      kind: latest.current.kind,
      configuration: policy?.configuration || {},
      readOnly,
      csrf: session?.csrf_token,
    });
  }
  useEffect(() => {
    function receive(event: MessageEvent) {
      if (
        event.origin !== window.location.origin ||
        event.source !== iframe.current?.contentWindow ||
        event.data?.source !== "policykit-authoring"
      )
        return;
      const data = event.data;
      if (data.type === "initialized") setReady(true);
      if (data.type === "generated" && !readOnly) {
        latest.current = {
          ...latest.current,
          code: data.script,
          state: data.state,
          name: data.name || latest.current.name,
          description: data.description || latest.current.description,
        };
        setDraft(latest.current);
      }
      if (data.type === "installed" && !readOnly) {
        queryClient.invalidateQueries();
        navigate(`/policies/${data.policy_id}`);
      }
      if (["save", "details"].includes(data.type)) {
        latest.current = {
          ...latest.current,
          state: data.state,
          name: latest.current.name || data.suggestedName || "",
        };
        setDraft(latest.current);
        if (data.type === "save" && latest.current.name && !readOnly)
          save.mutate();
        else setDetails(true);
      }
      if (data.type === "example" && !readOnly) {
        const state = exampleDraft();
        latest.current = {
          ...latest.current,
          state,
          name: "Message review",
          code: exampleCode,
          description:
            "Review posted messages and reject proposals containing “spam”.",
        };
        setDraft(latest.current);
        tell("example", { state, name: latest.current.name });
      }
      if (data.type === "new") {
        if (policy) navigate("/policies/new");
        else {
          latest.current = {
            state: emptyState(),
            name: "",
            code: blankCode,
            description: "",
            kind,
          };
          setDraft(latest.current);
          setReady(false);
          setReset((v) => v + 1);
        }
      }
    }
    window.addEventListener("message", receive);
    return () => window.removeEventListener("message", receive);
  }, [readOnly, kind, navigate, policy, save]);
  function edit(key: "name" | "description" | "code" | "kind", value: string) {
    latest.current = { ...latest.current, [key]: value };
    setDraft(latest.current);
  }
  return (
    <div className="original-authoring-page">
      {!ready && (
        <p className="original-authoring-loading">
          Loading the policy assistant…
        </p>
      )}
      <iframe
        key={reset}
        ref={iframe}
        title="Policy authoring"
        src="/policy-authoring/index.html"
        className="original-authoring-frame"
        style={{ visibility: ready ? "visible" : "hidden" }}
        onLoad={initialize}
      />
      <Modal
        isOpen={details}
        onOpenChange={setDetails}
        size="3xl"
        isDismissable
      >
        <Dialog aria-label="Policy details and code">
          <DialogHeader>Policy details &amp; code</DialogHeader>
          <DialogCloseButton />
          <DialogBody>
            <form
              id="policy-metadata"
              className="form-stack"
              onSubmit={(e) => {
                e.preventDefault();
                if (!readOnly) save.mutate();
              }}
            >
              <label htmlFor="policy-name">Name</label>
              <Input
                id="policy-name"
                value={draft.name}
                onChange={(e) => edit("name", e.target.value)}
                maxLength={100}
                required
                readOnly={readOnly}
              />
              <label htmlFor="policy-description">Description</label>
              <TextArea
                id="policy-description"
                rows={2}
                value={draft.description}
                onChange={(e) => edit("description", e.target.value)}
                maxLength={10000}
                readOnly={readOnly}
              />
              <label htmlFor="policy-kind">Policy type</label>
              <SelectField
                id="policy-kind"
                value={draft.kind}
                onChange={(e) => edit("kind", e.target.value)}
                disabled={readOnly}
              >
                <option value="platform">Platform</option>
                <option value="constitution">Constitutional</option>
              </SelectField>
              <>
                <label htmlFor="policy-code">PolicyKit script</label>
                <TextArea
                  id="policy-code"
                  className="script-editor"
                  rows={12}
                  spellCheck={false}
                  value={draft.code}
                  onChange={(e) => edit("code", e.target.value)}
                  maxLength={100000}
                  readOnly={readOnly}
                />
              </>
              {policy?.needs_rewrite && (
                <Notice>
                  This policy used the retired staged format. Its original
                  source is archived. Write and install a complete script before
                  reactivating it.
                </Notice>
              )}
              {!readOnly && (
                <p className="muted">
                  Saving keeps an inactive draft. Authoring edits do not
                  automatically update this script; generation results appear
                  separately for review.
                </p>
              )}
              {save.error && (
                <Notice tone="error" role="alert">
                  {save.error.message}
                </Notice>
              )}
            </form>
            {policy && <Runtime policy={policy} />}
          </DialogBody>
          <DialogFooter>
            {!readOnly && (
              <Button
                type="submit"
                form="policy-metadata"
                isDisabled={save.isPending || !draft.name.trim()}
              >
                {save.isPending ? "Saving…" : "Save draft"}
              </Button>
            )}
            <Button variant="outline" onPress={() => setDetails(false)}>
              Close
            </Button>
          </DialogFooter>
        </Dialog>
      </Modal>
    </div>
  );
}
export function AuthoringPage() {
  const { policyId } = useParams();
  const [search] = useSearchParams();
  const policy = useQuery({
    queryKey: ["policy", policyId],
    enabled: !!policyId,
    queryFn: () => api<PolicyRecord>(`/api/app/policies/${policyId}`),
  });
  const context = useQuery({
    queryKey: ["authoring-context"],
    queryFn: () => api<Context>("/api/app/agent/authoring/context"),
    retry: false,
  });
  if ((policyId && policy.isPending) || context.isPending)
    return <Page>Loading policy…</Page>;
  if (policy.error || context.error || !context.data)
    return (
      <Page>
        <Notice tone="error" role="alert">
          {policy.error?.message ||
            context.error?.message ||
            "Could not load authoring context."}
        </Notice>
      </Page>
    );
  return (
    <OriginalAuthoring
      key={policyId || "new"}
      policy={policy.data}
      kind={search.get("kind") === "constitution" ? "constitution" : "platform"}
      context={context.data}
    />
  );
}
