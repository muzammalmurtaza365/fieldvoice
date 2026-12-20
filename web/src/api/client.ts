import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

function cookie(name: string): string | undefined {
  const match = document.cookie.split("; ").find((part) => part.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : undefined;
}

// Django refuses a change from a signed-in browser without the token from its CSRF cookie.
const csrf: Middleware = {
  async onRequest({ request }) {
    if (SAFE.has(request.method)) return request;
    if (!cookie("csrftoken")) await globalThis.fetch(`${window.location.origin}/api/v1/auth/csrf`);
    const token = cookie("csrftoken");
    if (token) request.headers.set("X-CSRFToken", token);
    return request;
  },
};

// Types come from backend/openapi.yaml. Run `make contract` after changing the API.
export const api = createClient<paths>({
  baseUrl: window.location.origin,
  // Looked up on each call so tests can replace it.
  fetch: (request) => globalThis.fetch(request),
});
api.use(csrf);

/** An error the API sent, as one sentence for the person to read. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

const BY_STATUS: Record<number, string> = {
  403: "You are not allowed to do this. Reload the page and try again.",
  404: "Not found.",
  429: "Too many requests. Wait a minute and try again.",
};

export function describe(body: unknown, status = 0): string {
  // A short plain-text message is shown as is; an HTML error page never is.
  if (typeof body === "string" && body && body.length < 300 && !body.trimStart().startsWith("<")) {
    return body;
  }
  if (Array.isArray(body)) return body.map((item) => describe(item)).join(" ");
  if (body && typeof body === "object") {
    const { detail, ...fields } = body as Record<string, unknown>;
    if (typeof detail === "string") return detail;
    return Object.entries(fields)
      .map(([field, value]) => {
        const text = describe(value);
        return field === "non_field_errors" ? text : `${field.replaceAll("_", " ")}: ${text}`;
      })
      .join(" ");
  }
  return BY_STATUS[status] ?? "Something went wrong. Try again.";
}

/** The data of a response, or an ApiError that says what went wrong. */
export async function must<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw new ApiError(describe(error, response.status), response.status);
  return data as T;
}

/**
 * A key for one attempt at creating something. Retrying the same attempt sends the same key, so
 * the server creates it once; a new attempt (after success, or a change to the form) gets a new one.
 */
export function newKey(): string {
  return crypto.randomUUID();
}
