import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { App } from "./App";

function renderWith(fetchMock: typeof fetch) {
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <App />
    </QueryClientProvider>,
  );
}

const reply = (status: number, body: object) =>
  vi.fn(() => Promise.resolve(Response.json(body, { status })));

afterEach(() => {
  vi.unstubAllGlobals();
});

it("shows the release and each dependency", async () => {
  renderWith(reply(200, { ready: true, version: "abc123", database: true, redis: true }));
  expect(await screen.findByText("abc123")).toBeVisible();
  expect(screen.getAllByText("Working")).toHaveLength(2);
});

it("shows which dependency is down", async () => {
  renderWith(reply(503, { ready: false, version: "abc123", database: true, redis: false }));
  expect(await screen.findByText("Down")).toBeVisible();
  expect(screen.getByText("Working")).toBeVisible();
});

it("says so when the API cannot be reached", async () => {
  renderWith(vi.fn(() => Promise.reject(new TypeError("network"))));
  expect(await screen.findByRole("alert")).toHaveTextContent("cannot be reached");
});
