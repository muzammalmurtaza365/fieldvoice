import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { vi } from "vitest";

import { routes } from "../App";

export interface Call {
  method: string;
  path: string;
  headers: Headers;
  body: unknown;
}

type Handler = (call: Call) => Response | Promise<Response>;

export const json = (body: unknown, status = 200) => Response.json(body, { status });

/** A fake API: "METHOD /path" -> handler. Anything else is a 404, as on the real server. */
export function fakeApi(handlers: Record<string, Handler>) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const request = input instanceof Request ? input : new Request(input);
    const url = new URL(request.url);
    const type = request.headers.get("content-type") ?? "";
    const text = request.method === "GET" ? "" : await request.clone().text();
    const body: unknown = type.includes("json") && text ? JSON.parse(text) : text;
    const call = { method: request.method, path: url.pathname, headers: request.headers, body };
    calls.push(call);
    const handler = handlers[`${request.method} ${url.pathname}`];
    return handler ? handler(call) : json({ detail: "Not found." }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

export function renderAt(path: string) {
  document.cookie = "csrftoken=test-token";
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

export const ORG = "11111111-1111-4111-8111-111111111111";
export const STUDY = "22222222-2222-4222-8222-222222222222";
export const ME = { email: "lead@example.com", organizations: [{ id: ORG, name: "Acme", role: "owner" }] };

export function study(overrides: Record<string, unknown> = {}) {
  return {
    id: STUDY,
    title: "Why customers cancel",
    goal: "Learn why",
    audience: "Recent cancellations",
    consent_text: "We record answers.",
    draft_questions: [{ id: "q1", text: "What made you leave?", kind: "open", follow_ups: 1 }],
    status: "draft",
    version: null,
    counts: {},
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
    ...overrides,
  };
}
