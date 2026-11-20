# Kevin's original authoring interface

The authoring surface is preserved from
[`kevvnbk/policy-llm`](https://github.com/kevvnbk/policy-llm), commit `cca07ca`.
Its original HTML/CSS, block editor, two-level flow review, mechanism visualizations,
and governance templates live in `frontend/public/policy-authoring/`.

`AuthoringPage.tsx` is the React route adapter. It embeds that frontend-owned page
in a same-origin frame so PolicyKit's global CSS cannot change Kevin's layout.
React retains the navigation, session, policy metadata/code dialog, and existing
governed lifecycle controls. Django serves APIs only; these files are not Django
static assets or templates. Vite and Nginx serve the same frontend build.

The retained source is changed only for asset URLs and the PolicyKit integration
controls/scripts. `flow.css`, `viz.js`, and `governance_templates.json` match the
source. `flow.js` changes only its template JSON URL. The main inline stylesheet
is unchanged. `policykit.css` adds integration controls and narrow-screen layout.

`policykit.js` is the boundary adapter:

- Uses same-origin session cookies and CSRF headers for Django requests.
- Replaces standalone chat/flow/resolve/generate calls with authenticated API calls.
- Saves/restores conversation, inline edits, messages, review approvals, and test
  annotations with inactive policies through the React adapter.
- Derives community identity and roles from the signed-in community. Descriptive
  context remains editable; channel IDs and names come from Slack.
- Makes no model request when opening a page, restoring a draft, or loading the
  example. Sending chat may request one updated flow projection. Freeform field
  resolution and generation occur only after user input.
- Preserves Kevin's naming/generation dialog. A confirmed generation converts one
  draft to a specification and submits one coding-agent run; results can involve
  specification generation, code/scenario generation and at most one repair.
- Saves generated code into the draft and offers explicit installation only after
  passing actual-runtime scenarios. The scoped endpoint installs the tested artifact
  in the named community. No shared-secret deployment or Cloud Run proxy is exposed.

`Runtime.tsx` retains the existing policy lifecycle and local replay controls.
`model.ts` contains the shared serialized-state types; it does not duplicate the
original UI's flow or block rendering.

The live provider is configured on the backend. The native local stack reads
ignored `.local/authoring.env`; use `python3 scripts/dev.py restart-authoring` after
changing it. This refreshes only Django and the coding worker when no coding jobs
are pending, leaving the governance workers and ngrok tunnel alone.
