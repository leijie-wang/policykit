# PolicyKit frontend

Standalone React + TypeScript + Vite application. Kevin's existing React screens
are components in one routed app; Django supplies JSON and does not mount them
inside templates. `src/App.tsx` owns navigation; `src/pages/` contains policy
review, the agent workbench and community setup. API calls use session cookies
and CSRF through the Vite proxy.

Start the full local system with `python3 scripts/dev.py setup` then
`python3 scripts/dev.py up` from the repository root. Open
http://localhost:5173 and choose **Open local playground**.

For frontend-only development, keep the backend running and use `npm ci` followed
by `npm run dev` here. `POLICYKIT_BACKEND_URL` changes the proxy target (default
`http://127.0.0.1:8000`). Do not put provider secrets in frontend variables.

- `npm run build`: TypeScript check and production assets in `dist/`.
- `npm run preview`: locally serve the built app with the API proxy.
- `npm run test:e2e`: Playwright tests against the running local playground.
  Install Chromium first with `npx playwright install chromium`.

See [the architecture and local setup guide](../docs/frontend-backend.md) for
service boundaries, sample policies, backend configuration and known limits.
