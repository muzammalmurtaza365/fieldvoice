import { File as NodeFile } from "node:buffer";

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { fakeApi, json, ME, ORG, renderAt, study, STUDY } from "./test/render";

const STUDIES = `/api/v1/orgs/${ORG}/studies`;
const STUDY_URL = `${STUDIES}/${STUDY}`;

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("sends someone who is signed out to the sign-in page", async () => {
  fakeApi({ "GET /api/v1/auth/me": () => json({ detail: "Not signed in." }, 403) });
  const router = renderAt(`/o/${ORG}`);
  expect(await screen.findByRole("heading", { name: "Sign in" })).toBeVisible();
  expect(router.state.location.pathname).toBe("/sign-in");
});

it("signs in with the CSRF token and shows the API's error", async () => {
  const calls = fakeApi({
    "POST /api/v1/auth/sign-in": () => json({ detail: "Email or password is wrong." }, 400),
  });
  renderAt("/sign-in");
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-password" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is wrong.");
  expect(calls[0]?.headers.get("X-CSRFToken")).toBe("test-token");
});

it("retries a failed create with the same idempotency key", async () => {
  let attempts = 0;
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDIES}`]: () => json([]),
    [`POST ${STUDIES}`]: () => {
      attempts += 1;
      // The first response is lost on the way back.
      return attempts === 1 ? Promise.reject(new TypeError("network")) : json(study(), 201);
    },
    [`GET ${STUDY_URL}`]: () => json(study()),
  });
  const router = renderAt(`/o/${ORG}`);
  fireEvent.change(await screen.findByLabelText("New study title"), {
    target: { value: "Why customers cancel" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create study" }));
  expect(await screen.findByRole("alert")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Create study" }));
  await waitFor(() => {
    expect(router.state.location.pathname).toBe(`/o/${ORG}/studies/${STUDY}`);
  });
  const keys = calls.filter((c) => c.method === "POST").map((c) => c.headers.get("Idempotency-Key"));
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
});

it("saves questions before it lets you publish", async () => {
  let current = study();
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () => json(current),
    [`PATCH ${STUDY_URL}`]: (call) => {
      current = { ...current, ...(call.body as object), updated_at: "2026-12-02T00:00:00Z" };
      return json(current);
    },
    [`POST ${STUDY_URL}/publish`]: () => json({ id: "v1", number: 1 }, 201),
  });
  renderAt(`/o/${ORG}/studies/${STUDY}`);
  fireEvent.click(await screen.findByRole("button", { name: "Add question" }));
  const inputs = screen.getAllByLabelText(/^Question \d$/);
  fireEvent.change(inputs[1] as HTMLElement, { target: { value: "What would bring you back?" } });
  expect(screen.getByRole("button", { name: "Publish" })).toBeDisabled();

  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Publish" })).toBeEnabled();
  });
  const patch = calls.find((c) => c.method === "PATCH");
  expect(patch?.body).toMatchObject({
    draft_questions: [{ text: "What made you leave?" }, { text: "What would bring you back?" }],
  });
  fireEvent.click(screen.getByRole("button", { name: "Publish" }));
  await waitFor(() => {
    expect(calls.some((c) => c.path.endsWith("/publish"))).toBe(true);
  });
});

it("reports every skipped row of an import", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () => json(study({ status: "live", version: 1 })),
    [`GET ${STUDY_URL}/participants`]: () => json([]),
    [`POST ${STUDY_URL}/participants/import`]: () =>
      json(
        {
          created: 1,
          already_known: 0,
          invited: 1,
          skipped: [{ line: 3, reason: "Not a valid phone number or email" }],
        },
        201,
      ),
  });
  // jsdom's File cannot cross into Node's fetch, so this test uses Node's own File and FormData.
  const form = await new Request("http://local", { method: "POST", body: new URLSearchParams() })
    .formData();
  vi.stubGlobal("FormData", form.constructor);
  renderAt(`/o/${ORG}/studies/${STUDY}/participants`);
  const file = new NodeFile(["phone\n+14155550100\nnope\n"], "people.csv", { type: "text/csv" });
  fireEvent.change(await screen.findByLabelText("CSV file"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Import" }));
  const status = await screen.findByRole("status");
  expect(status).toHaveTextContent("1 invited");
  expect(within(status).getByText(/Line 3/)).toHaveTextContent("Not a valid phone number");
  const upload = calls.find((c) => c.method === "POST");
  expect(upload?.headers.get("content-type")).toContain("multipart/form-data");
  expect(upload?.headers.get("Idempotency-Key")).toBeTruthy();
});

it("shows each theme with the quotes behind it", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () => json(study({ status: "live", version: 1 })),
    [`GET ${STUDY_URL}/findings`]: () =>
      json({
        status: "done",
        interview_count: 6,
        hidden_small_groups: 1,
        questions: [
          { id: "q1", text: "What made you leave?", kind: "open" },
          { id: "q2", text: "How likely are you to return?", kind: "scale" },
        ],
        themes: [
          {
            question_id: "q1",
            title: "Price",
            summary: "Most left over price.",
            interview_count: 5,
            evidence: [{ quote: "too expensive", interview_id: "i1", turn_sequence: 4 }],
          },
        ],
        scales: { q2: { "2": 4, "4": 2 } },
        choices: {},
      }),
  });
  renderAt(`/o/${ORG}/studies/${STUDY}/findings`);
  expect(await screen.findByRole("heading", { name: /Price/ })).toBeVisible();
  expect(screen.getByText(/too expensive/)).toBeVisible();
  expect(screen.getByRole("link", { name: "Source" })).toHaveAttribute(
    "href",
    `/o/${ORG}/studies/${STUDY}/interviews/i1#turn-4`,
  );
  expect(screen.getByText(/1 theme is hidden/)).toBeVisible();
  expect(screen.getByRole("link", { name: /Export answers/ })).toHaveAttribute(
    "href",
    `${STUDY_URL}/export.csv`,
  );
});

const SESSION = "/api/p/v1/interviews/tok.en";

it("runs an interview, and resends a lost reply after the same turn", async () => {
  let replies = 0;
  const calls = fakeApi({
    [`GET ${SESSION}`]: () =>
      json({ organization: "Acme", study: "Why customers cancel", status: "invited", ended: false, turns: [] }),
    [`POST ${SESSION}`]: () =>
      json({
        organization: "Acme",
        study: "Why customers cancel",
        status: "in_progress",
        ended: false,
        turns: [{ sequence: 1, speaker: "agent", text: "Do you agree to take part?", created_at: "" }],
      }),
    [`POST ${SESSION}/reply`]: () => {
      replies += 1;
      if (replies === 1) return Promise.reject(new TypeError("network"));
      return json({
        ended: false,
        turns: [{ sequence: 3, speaker: "agent", text: "What made you leave?", created_at: "" }],
      });
    },
  });
  renderAt("/i/tok.en");
  fireEvent.click(await screen.findByRole("button", { name: "Start the interview" }));
  expect(await screen.findByText("Do you agree to take part?")).toBeVisible();

  const box = screen.getByLabelText("Your answer");
  fireEvent.change(box, { target: { value: "yes" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("not sent");
  expect(box).toHaveValue("yes");

  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("What made you leave?")).toBeVisible();
  const sent = calls.filter((c) => c.path.endsWith("/reply")).map((c) => c.body);
  expect(sent).toEqual([
    { after: 1, text: "yes" },
    { after: 1, text: "yes" },
  ]);
  // Participant pages need no CSRF token: they have no session to protect.
  expect(screen.getByText("yes")).toBeVisible();
});

it("lets a participant opt out without starting", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const session = { organization: "Acme", study: "S", status: "invited", ended: false, turns: [] };
  const calls = fakeApi({
    [`GET ${SESSION}`]: () => json(session),
    [`POST ${SESSION}/opt-out`]: () => json({ ...session, status: "opted_out", ended: true }),
  });
  renderAt("/i/tok.en");
  fireEvent.click(await screen.findByRole("button", { name: /contact me again/ }));
  expect(await screen.findByRole("status")).toHaveTextContent("won’t be contacted again");
  expect(calls.some((c) => c.path.endsWith("/opt-out"))).toBe(true);
});

it("says when an interview link is not valid", async () => {
  fakeApi({});
  renderAt("/i/bad");
  expect(await screen.findByRole("alert")).toHaveTextContent("This link is not valid");
});

it("shows the release and each dependency on the status page", async () => {
  fakeApi({
    "GET /readyz": () => json({ ready: false, version: "abc123", database: true, redis: false }, 503),
  });
  renderAt("/status");
  expect(await screen.findByText("abc123")).toBeVisible();
  expect(screen.getByText("Down")).toBeVisible();
  expect(screen.getByText("Working")).toBeVisible();
});

it("never shows an HTML error page as a message", async () => {
  fakeApi({
    "POST /api/v1/auth/sign-in": () =>
      new Response("<!DOCTYPE html><title>403 Forbidden</title>", {
        status: 403,
        headers: { "content-type": "text/html" },
      }),
  });
  renderAt("/sign-in");
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "a@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password-1" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("not allowed");
  expect(alert).not.toHaveTextContent("DOCTYPE");
});
