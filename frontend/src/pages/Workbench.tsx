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
type Stage = { status: string; output?: unknown; error?: string };
type Run = {
  id: string;
  mode: string;
  policy_text: string;
  status: string;
  created_at: string;
  result: { error?: string; stages?: Record<string, Stage> };
};
const stageLabels: Record<string, string> = {
  headers: "Plan",
  script: "Script",
  tests: "Scenarios",
  execute: "Run",
  revise: "Revise",
  report: "Report",
};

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
      api<{ live_generation: boolean; source_available: boolean }>(
        "/api/app/agent/health",
      ),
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
      setSelectedRun(result.id);
      setSelectedStage("execute");
      queryClient.invalidateQueries({ queryKey: ["agent-runs"] });
    },
  });
  const update = (field: "policy_text" | "script", text: string) => {
    if (value) setDraft({ ...value, [field]: text });
  };
  const busy =
    submit.isPending || ["queued", "running"].includes(run.data?.status || "");
  const stage = run.data?.result.stages?.[selectedStage];
  return (
    <div className="workspace-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">EXPLORE BEFORE YOU INSTALL</p>
          <h1>Policy workbench</h1>
          <p>
            Describe a rule, inspect its script, and try it against community
            scenarios.
          </p>
        </div>
        <span className="status-chip">Sandbox</span>
      </div>
      <div className="workbench-grid">
        <section className="panel workbench-editor">
          <div className="panel-title">
            <h2>Your policy</h2>
            <select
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
            </select>
          </div>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit.mutate();
            }}
          >
            <label htmlFor="policy-description">What should happen?</label>
            <textarea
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
                <textarea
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
                  <textarea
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
            <button
              className="primary-button"
              disabled={
                busy ||
                !value ||
                !session?.user?.is_admin ||
                !health.data?.source_available
              }
            >
              {busy
                ? "Running pipeline…"
                : mode === "generate"
                  ? "Generate and test"
                  : "Run scenarios"}
            </button>
            {(submit.error || examples.error || health.error) && (
              <p className="notice error" role="alert">
                {(submit.error || examples.error || health.error)?.message}
              </p>
            )}
          </form>
        </section>
        <div className="panel-stack">
          <section className="panel results-panel">
            <div className="panel-title">
              <h2>Results</h2>
              {run.data && (
                <span
                  className={`status-chip ${run.data.status === "failed" ? "failed" : ""}`}
                >
                  {run.data.status}
                </span>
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
              <p role="status" className="notice">
                The coding agent is running the pipeline. Results will appear
                here.
              </p>
            )}
            {run.error && (
              <p role="alert" className="notice error">
                {run.error.message}
              </p>
            )}
            {run.data?.result.error && (
              <p role="alert" className="notice error">
                {run.data.result.error}
              </p>
            )}
            {run.data?.result.stages && (
              <>
                <div
                  className="stage-tabs"
                  role="tablist"
                  aria-label="Pipeline stages"
                >
                  {Object.entries(stageLabels).map(([key, label]) => (
                    <button
                      key={key}
                      role="tab"
                      aria-selected={selectedStage === key}
                      onClick={() => setSelectedStage(key)}
                    >
                      {label}
                      <small>{run.data?.result.stages?.[key]?.status}</small>
                    </button>
                  ))}
                </div>
                <div className="stage-output" role="tabpanel">
                  <h3>{stageLabels[selectedStage]}</h3>
                  {stage?.error && (
                    <p className="notice error">{stage.error}</p>
                  )}
                  {selectedStage === "report" &&
                  stage?.output &&
                  typeof stage.output === "object" ? (
                    <p className="report-summary">
                      {String((stage.output as { summary: string }).summary)}
                    </p>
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
                <p className="muted contract-note">
                  These results use Brian’s sandbox runtime. Installing a policy
                  requires checking it against PolicyKit’s runtime.
                </p>
              </>
            )}
          </section>
          <section className="panel">
            <h2>Recent runs</h2>
            {history.data?.length === 0 && (
              <p className="muted">Your community’s runs will appear here.</p>
            )}
            {history.error && <p role="alert">{history.error.message}</p>}
            <div className="run-list">
              {history.data?.map((item) => (
                <button
                  className={item.id === selectedRun ? "selected" : ""}
                  key={item.id}
                  onClick={() => setSelectedRun(item.id)}
                >
                  <span>{item.policy_text}</span>
                  <small>
                    {item.id === selectedRun
                      ? run.data?.status || item.status
                      : item.status}{" "}
                    · {new Date(item.created_at).toLocaleString()}
                  </small>
                </button>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
