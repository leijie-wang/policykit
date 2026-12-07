import type { AuthoringState } from "./policy-authoring/model";
import { csrfHeaders } from "./csrf";

export async function api<T>(
  url: string,
  options: RequestInit = {},
): Promise<T> {
  const response = await fetch(url, {
    ...options,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...csrfHeaders(),
      ...options.headers,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(
      typeof body === "string"
        ? body
        : (Array.isArray(body) ? body.join(" ") : body.detail || body.error) ||
          `Request failed (${response.status})`,
    );
  }
  return body as T;
}

export type Session = {
  authenticated: boolean;
  local_demo: boolean;
  csrf_token: string;
  user?: { id: number; name: string; is_admin: boolean };
  community?: { id: number; name: string; platform?: string };
};

export type PolicyRecord = {
  id: number;
  name: string;
  description: string | null;
  kind: string;
  runtime: string;
  is_active: boolean;
  initialized?: boolean;
  script_code?: string;
  needs_rewrite?: boolean;
  authoring?: AuthoringState | null;
  handlers?: Record<string, string[]>;
  configuration?: Record<string, unknown>;
  capabilities?: string[];
  revision?: number;
  subscriptions?: {
    event_type: string;
    handler: string;
    conditions?: Record<string, unknown> | null;
  }[];
};
