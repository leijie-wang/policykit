// Serialized contract shared by the React route and Kevin's retained UI (cca07ca).
export type Value =
  | string
  | number
  | boolean
  | string[]
  | { amount: number; unit: string }
  | null;
export type Field = {
  name?: string;
  id?: string;
  label?: string;
  type: string;
  value: Value;
  options?: string[];
  resolved?: boolean;
  optional?: boolean;
  inferred?: boolean;
  structural?: boolean;
  rationale?: string;
  note?: string;
  warning?: string;
  placeholder?: string;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  units?: string[];
};
export type Block = {
  id: string;
  type: "definition" | "trigger" | "procedure" | "action" | "setting";
  parentId?: string | null;
  relation?: "branch" | "otherwise" | null;
  edgeLabel?: string | null;
  label: string;
  sentenceTemplate?: string;
  fields: Field[];
  variables?: {
    name: string;
    kind: string;
    boundTo?: string;
    producedBy?: string;
    label?: string;
  }[];
};
export type Form = { policy_type: string; blocks: Block[]; fields: Field[] };
export type Option = {
  label: string;
  description?: string;
  is_escape_hatch?: boolean;
  viz_type?: string;
};
export type Matrix = {
  dimensions: string[];
  mechanisms: string[];
  ratings: number[][];
  notes?: string[];
};
export type Message = {
  role: "user" | "assistant";
  text: string;
  options?: Option[];
  matrix?: Matrix | null;
};
export const primitives = {
  trigger: "When does this start?",
  select: "Who decides?",
  gather: "How do people weigh in?",
  window: "How long?",
  decide: "What counts as yes?",
  act: "What happens?",
  escalate: "Where does it go next?",
  record: "What is remembered?",
  judge: "Is an AI making a call?",
};
export type Primitive = keyof typeof primitives;
export type FlowNode = {
  id: string;
  type: Primitive;
  label: string;
  answer?: string;
  bindings: string[];
  source_blocks: string[];
  message?: string;
  message_drafted?: boolean;
  dials?: Record<string, string>;
  who?: string;
  format?: string;
  rule?: string;
  default?: string;
  visibility?: string;
};
export type Edge = [string, string, { when?: string; default?: boolean }];
export type Flow = {
  purpose?: string;
  values?: string[];
  nodes: FlowNode[];
  edges: Edge[];
};
export type AuthoringState = {
  version: 1;
  form: Form;
  messages: Message[];
  approvals: Record<string, string>;
  flow?: Flow;
  flow_hash?: string;
  script_form_hash?: string;
  original?: Record<string, unknown>;
};
export type ChatReply = {
  reply: string;
  options?: Option[];
  matrix?: Matrix | null;
  form?: Form | null;
};
export const emptyState = (): AuthoringState => ({
  version: 1,
  form: { policy_type: "", blocks: [], fields: [] },
  messages: [],
  approvals: {},
});
export const fieldName = (f: Field) => f.name || f.id || "";
export const formHash = (f: Form) => JSON.stringify(f);
