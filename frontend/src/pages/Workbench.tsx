import { Tabs } from "../components/ui/tabs";
import { TextArea } from "../react-aria-components-tailwind-starter/field";
import {
  Page,
  Badge,
  Panel,
  SelectField,
  PageHeading,
  Notice,
} from "../components/ui/layout";
import { Button } from "../react-aria-components-tailwind-starter/button";
import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { queryClient } from "../query";
import { useSession } from "../session";
type Example = {
  id: string;
  name: string;
  policy_text: string;
  script: string;
  scenarios: unknown[];
};
type Stage = {
  status: string;
  output?: unknown;
  error?: string;
};
type Run = {
  id: string;
  mode: string;
  policy_text: string;
  status: string;
  policy_name?: string;
  created_at: string;
  installed_policy_id?: number;
  community_name?: string;
  result: {
    error?: string;
    runtime?: string;
    capabilities?: string[];
    configuration?: Record<string, unknown>;
    stages?: Record<string, Stage>;
  };
};
const stageLabels: Record<string, string> = {
  headers: "Plan",
  script: "Script",
  tests: "Scenarios",
  execute: "Run",
  revise: "Revise",
  report: "Report",
};
function reportSummary(output: object): string {
  const report = output as {
    summary?: string;
    scenarios?: { passed: boolean }[];
  };
  if (report.scenarios)
    return `${report.scenarios.filter((s) => s.passed).length}/${report.scenarios.length} scenarios passed`;
  return report.summary || "Review the execution report below.";
}
export function Workbench() {
  const session = useSession().data;
  const [draft, setDraft] = useState<Example | null>(null);
  const [mode, setMode] = useState("supplied");
  const [scenarioText, setScenarioText] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<string | null>(null);
  const [selectedStage, setSelectedStage] = useState("execute");
  const examples = useQuery({
    queryKey: ["agent-examples"],
    queryFn: () => api<Example[]>("/api/app/agent/examples"),
  });
  const health = useQuery({
    queryKey: ["agent-health"],
    queryFn: () =>
      api<{
        live_generation: boolean;
        source_available: boolean;
      }>("/api/app/agent/health"),
    retry: false,
  });
  const history = useQuery({
    queryKey: ["agent-runs"],
    queryFn: () => api<Run[]>("/api/app/agent/runs"),
  });
  const value = draft || examples.data?.[0];
  const scenarios =
    scenarioText ?? JSON.stringify(value?.scenarios || [], null, 2);
  const run = useQuery({
    queryKey: ["agent-run", selectedRun],
    enabled: !!selectedRun,
    queryFn: () => api<Run>(`/api/app/agent/runs/${selectedRun}`),
    refetchInterval: (query) =>
      ["queued", "running"].includes(query.state.data?.status || "queued")
        ? 1000
        : false,
  });
  const submit = useMutation({
    mutationFn: () => {
      if (!value) throw new Error("Choose a sample or enter a policy first");
      let parsed: unknown = [];
      if (mode === "supplied") {
        try {
          parsed = JSON.parse(scenarios);
        } catch {
          throw new Error("Scenarios must contain valid JSON");
        }
        if (!Array.isArray(parsed) || !parsed.length)
          throw new Error("Add at least one scenario");
      }
      return api<Run>("/api/app/agent/runs", {
        method: "POST",
        body: JSON.stringify({
          mode,
          policy_text: value.policy_text,
          script: mode === "supplied" ? value.script : "",
          scenarios: parsed,
        }),
      });
    },
    onSuccess: (result) => {
      install.reset();
      setSelectedRun(result.id);
      setSelectedStage("execute");
      queryClient.invalidateQueries({ queryKey: ["agent-runs"] });
    },
  });
  const install = useMutation({
    mutationFn: () =>
      api<{ policy_id: number }>(`/api/app/agent/runs/${selectedRun}/install`, {
        method: "POST",
        body: JSON.stringify({ confirm: true }),
      }),
    onSuccess: () => {
      queryClient.invalidateQueries();
    },
  });
  const update = (field: "policy_text" | "script", text: string) => {
    if (value) setDraft({ ...value, [field]: text });
  };
  const busy =
    submit.isPending || ["queued", "running"].includes(run.data?.status || "");
  const stage = run.data?.result.stages?.[selectedStage];
  return (
    <Page>
      <PageHeading
        title={<>Scenario tests</>}
        description={
          <>
            Describe a rule, inspect its script, and try it against community
            scenarios.
          </>
        }
        eyebrow={
          <>
            <p className="eyebrow">EXPLORE BEFORE YOU INSTALL</p>
          </>
        }
        actions={
          <>
            <Badge>Sandbox</Badge>
          </>
        }
      />
      <div className="workbench-grid">
        <Panel className="workbench-editor">
          <div className="panel-title">
            <h2>Your policy</h2>
            <SelectField
              aria-label="Sample policy"
              value={value?.id || ""}
              onChange={(e) => {
                const sample = examples.data?.find(
                  (item) => item.id === e.target.value,
                );
                if (sample) {
                  setDraft(sample);
                  setScenarioText(null);
                }
              }}
            >
              {examples.data?.map((example) => (
                <option key={example.id} value={example.id}>
                  {example.name}
                </option>
              ))}
            </SelectField>
          </div>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit.mutate();
            }}
          >
            <label htmlFor="policy-description">What should happen?</label>
            <TextArea
              id="policy-description"
              rows={3}
              value={value?.policy_text || ""}
              onChange={(event) => update("policy_text", event.target.value)}
              required
            />
            <fieldset className="mode-options">
              <legend>How to run</legend>
              <label>
                <input
                  type="radio"
                  checked={mode === "supplied"}
                  onChange={() => setMode("supplied")}
                />{" "}
                Test supplied script
              </label>
              <label>
                <input
                  type="radio"
                  checked={mode === "generate"}
                  disabled={!health.data?.live_generation}
                  onChange={() => setMode("generate")}
                />{" "}
                Generate and test
              </label>
            </fieldset>
            {!health.data?.live_generation && (
              <p className="muted">
                Live generation is not enabled. Sample scripts and scenarios are
                ready to test.
              </p>
            )}
            {mode === "supplied" && (
              <>
                <label htmlFor="policy-script">Python script</label>
                <TextArea
                  className="code-editor"
                  spellCheck={false}
                  id="policy-script"
                  value={value?.script || ""}
                  onChange={(event) => update("script", event.target.value)}
                  rows={15}
                  required
                />
                <details>
                  <summary>Test scenarios</summary>
                  <label htmlFor="policy-scenarios" className="muted">
                    Scenario JSON
                  </label>
                  <TextArea
                    className="code-editor"
                    spellCheck={false}
                    id="policy-scenarios"
                    rows={12}
                    value={scenarios}
                    onChange={(e) => setScenarioText(e.target.value)}
                  />
                </details>
              </>
            )}
            <Button
              isDisabled={
                busy ||
                !value ||
                !session?.user?.is_admin ||
                !health.data?.source_available
              }
              type="submit"
              variant="solid"
            >
              {busy
                ? "Running pipeline…"
                : mode === "generate"
                  ? "Generate and test"
                  : "Run scenarios"}
            </Button>
            {(submit.error || examples.error || health.error) && (
              <Notice role="alert" tone="error">
                {(submit.error || examples.error || health.error)?.message}
              </Notice>
            )}
          </form>
        </Panel>
        <div className="panel-stack">
          <Panel className="results-panel">
            <div className="panel-title">
              <h2>Results</h2>
              {run.data && (
                <Badge
                  className={`status-chip ${run.data.status === "failed" ? "failed" : ""}`}
                >
                  {run.data.status}
                </Badge>
              )}
            </div>
            {!selectedRun && (
              <div className="results-empty">
                <span aria-hidden>↗</span>
                <h3>Give your policy a rehearsal</h3>
                <p>
                  Run the sample to see which scenarios pass and what actions
                  the script takes.
                </p>
              </div>
            )}
            {busy && (
              <Notice role="status" tone="info">
                The coding agent is running the pipeline. Results will appear
                here.
              </Notice>
            )}
            {run.error && (
              <Notice role="alert" tone="error">
                {run.error.message}
              </Notice>
            )}
            {run.data?.result.error && (
              <Notice role="alert" tone="error">
                {run.data.result.error}
              </Notice>
            )}
            {run.data?.status === "completed" &&
              run.data.result.runtime === "policykit-script-v2" &&
              session?.user?.is_admin && (
                <div className="page-stack">
                  <p>
                    Installing enables the tested script and its scheduled work
                    in {run.data.community_name || session.community?.name}.
                  </p>
                  <details>
                    <summary>Review script permissions</summary>
                    <ul>
                      {run.data.result.capabilities?.map((capability) => (
                        <li key={capability}>{capability}</li>
                      ))}
                    </ul>
                  </details>
                  {run.data.installed_policy_id || install.data ? (
                    <a
                      href={`/policies/${run.data.installed_policy_id || install.data?.policy_id}`}
                    >
                      Open installed policy
                    </a>
                  ) : (
                    <Button
                      isDisabled={install.isPending}
                      onPress={() => install.mutate()}
                    >
                      Install tested policy
                    </Button>
                  )}
                  {install.error && (
                    <Notice tone="error" role="alert">
                      {install.error.message}
                    </Notice>
                  )}
                </div>
              )}
            {run.data?.result.stages && (
              <>
                <Tabs
                  label="Pipeline stages"
                  selectedKey={selectedStage}
                  onSelectionChange={setSelectedStage}
                  items={Object.entries(stageLabels).map(([id, label]) => ({
                    id,
                    label,
                    detail: run.data?.result.stages?.[id]?.status,
                  }))}
                >
                  <div className="stage-output">
                    <h3>{stageLabels[selectedStage]}</h3>
                    {stage?.error && (
                      <Notice tone="error">{stage.error}</Notice>
                    )}
                    {selectedStage === "report" &&
                    stage?.output &&
                    typeof stage.output === "object" ? (
                      <>
                        <p className="report-summary">
                          {reportSummary(stage.output)}
                        </p>
                        <pre className="json-view">
                          {JSON.stringify(stage.output, null, 2)}
                        </pre>
                      </>
                    ) : (
                      <pre className="json-view">
                        {typeof stage?.output === "string"
                          ? stage.output
                          : JSON.stringify(
                              stage?.output ?? "No output for this stage.",
                              null,
                              2,
                            )}
                      </pre>
                    )}
                  </div>
                </Tabs>
                <p className="muted contract-note">
                  {run.data.result.runtime === "policykit-script-v2"
                    ? "Scenarios use PolicyKit’s runtime with simulated Slack effects. Review the script and report before installing."
                    : "This is an older test report. Run the script against the current PolicyKit runtime before installing."}
                </p>
              </>
            )}
          </Panel>
          <Panel>
            <h2>Recent runs</h2>
            {history.data?.length === 0 && (
              <p className="muted">Your community’s runs will appear here.</p>
            )}
            {history.error && <p role="alert">{history.error.message}</p>}
            <div className="run-list">
              {history.data?.map((item) => (
                <Button
                  className={item.id === selectedRun ? "selected" : ""}
                  key={item.id}
                  onPress={() => {
                    install.reset();
                    setSelectedRun(item.id);
                  }}
                  type="button"
                  variant="unstyle"
                >
                  <span>{item.policy_name || item.policy_text}</span>
                  <small>
                    {item.id === selectedRun
                      ? run.data?.status || item.status
                      : item.status}{" "}
                    · {new Date(item.created_at).toLocaleString()}
                  </small>
                </Button>
              ))}
            </div>
          </Panel>
        </div>
      </div>
    </Page>
  );
}
