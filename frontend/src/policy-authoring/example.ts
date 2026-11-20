import { emptyState, formHash, type AuthoringState } from "./model";

// Same PolicyKit runtime and behavior as webapi/demo.py's Message review policy.
export const exampleCode = `def setup(ctx):
    ctx.on("message_posted", review_message)

def review_message(event, ctx):
    text = event.data.get("text", "")
    run = ctx.runs.start("Message review")
    run.state.set("message", text)
    if "spam" in text.lower():
        ctx.log("Message rejected by the spam rule")
        run.state.set("outcome", "rejected")
    else:
        run.state.set("outcome", "approved")
    run.complete()
`;
export function exampleDraft(): AuthoringState {
  const state = emptyState();
  state.form = {
    policy_type: "Review new messages",
    fields: [],
    blocks: [
      { id: "policy", type: "definition", label: "Message review", fields: [] },
      {
        id: "start",
        type: "trigger",
        parentId: "policy",
        label: "A message is posted",
        sentenceTemplate: "When {{event}} arrives",
        fields: [
          {
            name: "event",
            label: "Event",
            type: "dropdown",
            value: "message_posted",
            options: ["message_posted"],
            resolved: true,
          },
        ],
      },
      {
        id: "remember",
        type: "action",
        parentId: "policy",
        label: "Remember the message",
        sentenceTemplate: "{{record}}",
        fields: [
          {
            name: "record",
            label: "Saved information",
            type: "text",
            value: "Save the message text as last_message",
            resolved: true,
          },
        ],
      },
      {
        id: "check",
        type: "procedure",
        parentId: "policy",
        label: "Check the message",
        sentenceTemplate:
          "Does the message contain {{keyword}} (ignoring case)?",
        fields: [
          {
            name: "keyword",
            label: "Flagged word",
            type: "text",
            value: "spam",
            resolved: true,
          },
        ],
      },
      {
        id: "reject",
        type: "action",
        parentId: "check",
        relation: "branch",
        edgeLabel: "Yes",
        label: "Reject the message",
        sentenceTemplate: "{{outcome}}",
        fields: [
          {
            name: "outcome",
            label: "Outcome",
            type: "text",
            value: "Log the rejection and reject the proposal",
            resolved: true,
          },
        ],
      },
      {
        id: "approve",
        type: "action",
        parentId: "check",
        relation: "otherwise",
        edgeLabel: "No",
        label: "Approve the message",
        sentenceTemplate: "{{outcome}}",
        fields: [
          {
            name: "outcome",
            label: "Outcome",
            type: "text",
            value: "Approve the proposal",
            resolved: true,
          },
        ],
      },
    ],
  };
  state.script_form_hash = formHash(state.form);
  return state;
}
