# PolicyKit frontend

The frontend owns React community pages and Kevin's retained original authoring
page. `frontend/src/App.tsx` owns routing. `frontend/src/policy-authoring/` embeds
Kevin's frontend-owned HTML/CSS/JavaScript in a same-origin frame, preserving his
layout; Django supplies authenticated APIs. See the [authoring integration](policy-authoring-frontend.md).

Paths below are relative to `frontend/` unless stated otherwise.

Start the full local system with `python3 scripts/dev.py setup` then
`python3 scripts/dev.py up` from the repository root. Open
http://localhost:5173 and choose **Open local playground**.

For frontend-only development, keep the backend running and use `npm ci` followed
by `npm run dev` in `frontend/`. `POLICYKIT_BACKEND_URL` changes the proxy target (default
`http://127.0.0.1:8000`). Do not put provider secrets in frontend variables.

- `npm run build`: TypeScript check and production assets in `dist/`.
- `npm run preview`: locally serve the built app with the API proxy.
- `npm run test:e2e`: Playwright tests against the running local playground.
  Install Chromium first with `npx playwright install chromium`.

See [the architecture and local setup guide](frontend-backend.md) for
service boundaries, sample policies, backend configuration and known limits.

## Shared UI conventions

Keep the React community pages consistent by composing the existing components.
Kevin's retained authoring page intentionally keeps its original styles:

- `src/tokens.css` is the source for the PolicyKit palette, typography, radii,
  and spacing. Both Tailwind aliases and the React Aria controls use these tokens.
- `src/components/ui/layout.tsx` provides `Page`, `PageHeading`, `Panel`, `Badge`,
  `Notice`, `Brand`, and the common login layout. Use these across pages.
- Use the existing React Aria `Button` for actions. Its default is the primary
  button; `outline`, `plain`, and `link` cover secondary actions. For navigation,
  use `Button asChild` around a router `Link` or an anchor. This uses the same
  style implementation without nesting interactive elements. Do not add a
  second button stylesheet or page-specific button colors/padding.
- `Input` and `TextArea` share their control styles with `SelectField`. Settings
  and pipeline stages share the keyboard-accessible `Tabs` component. Keep native
  radio/checkbox semantics, explicit labels, focus states, and disabled behavior.
- Put shared control styling in `src/components/ui/ui.css`; keep page arrangement
  in `workspace.css`. Page components should not hardcode color values or inline
  presentation styles. `unstyle` is reserved for composed controls such as the
  run-history selector, not a replacement for the standard action variants.

`src/assets/policykit-logo.svg` is the existing PolicyKit scroll-and-quill SVG,
preserved from the retired Django static assets. The
frontend owns its asset so it does not depend on Django static serving. `Brand`
is its single UI entry point; the favicon uses the same asset.

`public/static/policyengine/pdf/policykit_uist2020.pdf` preserves the research
paper's existing public URL. All compiled output goes in `dist/`; the old
multi-entry `assets/` output and Yarn install state have been removed. npm is the
only frontend package manager. Django's admin assets use `/backend-static/`
through the proxy and are collected separately in the repository's `.local/`.

In Docker, a Node build stage produces `dist/`, then Nginx serves it on container
port 8080. `nginx.conf` owns SPA fallback and proxies backend routes to
`backend:8000`; the runtime image has no Node dependencies. The Compose host port
defaults to 5173 and can be changed with `POLICYKIT_HTTP_PORT`. For browser checks
on another port, set `POLICYKIT_TEST_URL` (for example, `http://localhost:5174`).
