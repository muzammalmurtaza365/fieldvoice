import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { fakeApi, json, ME, ORG, renderAt, study, STUDY } from "./test/render";

const STUDY_URL = `/api/v1/orgs/${ORG}/studies/${STUDY}`;
const PERSON = "33333333-3333-4333-8333-333333333333";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function participant(overrides: Record<string, unknown> = {}) {
  return {
    interview_id: "44444444-4444-4444-8444-444444444444",
    participant_id: PERSON,
    name: "Dana Novak",
    external_ref: "",
    status: "invited",
    has_phone: true,
    deleted: false,
    payout_status: null,
    link: "http://localhost/i/abc",
    started_at: null,
    ended_at: null,
    ...overrides,
  };
}

it("asks before deleting a participant, and sends one key per person", async () => {
  let deleted = false;
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () => json(study({ status: "live", version: 1 })),
    [`GET ${STUDY_URL}/participants`]: () => json([participant({ deleted })]),
    [`POST /api/v1/orgs/${ORG}/participants/${PERSON}/delete`]: () => {
      deleted = true;
      return json({ id: "d1", status: "pending" }, 202);
    },
  });
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  renderAt(`/o/${ORG}/studies/${STUDY}/participants`);
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  expect(calls.some((c) => c.path.endsWith("/delete"))).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(await screen.findByText(/Deleting from every store/)).toBeVisible();
  expect(confirm).toHaveBeenCalledTimes(2);
  const sent = calls.find((c) => c.path.endsWith("/delete"));
  expect(sent?.headers.get("Idempotency-Key")).toBe(`delete-${PERSON}`);
  expect(await screen.findByText("Deleted")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Call" })).toBeNull();
});

it("shows why a call was refused", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () => json(study({ status: "live", version: 1 })),
    [`GET ${STUDY_URL}/participants`]: () => json([participant()]),
    [`POST ${STUDY_URL}/interviews/44444444-4444-4444-8444-444444444444/call`]: () =>
      json({ detail: "This participant asked not to be contacted." }, 409),
  });
  renderAt(`/o/${ORG}/studies/${STUDY}/participants`);
  fireEvent.click(await screen.findByRole("button", { name: "Call" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("asked not to be contacted");
});

it("shows the payout ledger and a reconciliation pause", async () => {
  fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET ${STUDY_URL}`]: () =>
      json(
        study({ status: "live", version: 1, payout_amount_minor: 1500, payout_currency: "USD" }),
      ),
    [`GET ${STUDY_URL}/payouts`]: () =>
      json({
        paused: true,
        ledger: [{ kind: "reserve", amount_minor: 3000, entries: 2 }],
        last_reconciliation: {
          id: "r1",
          status: "mismatch",
          checked: 2,
          mismatches: [],
          resolved_at: null,
          created_at: "2026-12-21T10:00:00Z",
        },
        payouts: [
          {
            id: "p1",
            interview_id: null,
            amount_minor: 1500,
            currency: "USD",
            status: "blocked",
            reference: "fv_1",
            reason: "The interview was too short.",
            created_at: "2026-12-21T10:00:00Z",
            updated_at: "2026-12-21T10:00:00Z",
          },
        ],
      }),
  });
  renderAt(`/o/${ORG}/studies/${STUDY}/payouts`);
  expect(await screen.findByRole("alert")).toHaveTextContent("Payouts are paused");
  expect(screen.getByText("Mismatch")).toBeVisible();
  expect(screen.getByText("$30.00")).toBeVisible();
  expect(screen.getByText("Not eligible")).toBeVisible();
  expect(screen.getByText("The interview was too short.")).toBeVisible();
});

it("lists deletions with what a failed check found, and saves retention", async () => {
  const calls = fakeApi({
    "GET /api/v1/auth/me": () => json(ME),
    [`GET /api/v1/orgs/${ORG}/data-settings`]: () =>
      json({ retention_days: 365, legal_hold: false }),
    [`PATCH /api/v1/orgs/${ORG}/data-settings`]: (call) => json(call.body),
    [`GET /api/v1/orgs/${ORG}/deletions`]: () =>
      json([
        {
          id: "d1",
          participant_id: PERSON,
          reason: "request",
          status: "failed",
          steps: {},
          remaining: { "postgres.turn": 0, "warehouse.interviews": 1 },
          checks: 2,
          created_at: "2026-12-21T10:00:00Z",
          verified_at: null,
        },
        {
          id: "d2",
          participant_id: PERSON,
          reason: "retention",
          status: "done",
          steps: {},
          remaining: { "postgres.turn": 0 },
          checks: 2,
          created_at: "2026-12-20T10:00:00Z",
          verified_at: "2026-12-21T10:00:00Z",
        },
      ]),
  });
  renderAt(`/o/${ORG}/data`);
  expect(await screen.findByText("warehouse.interviews: 1")).toBeVisible();
  expect(screen.getByText("Deleted and verified")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Keep data for (days)"), { target: { value: "90" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => {
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      retention_days: 90,
      legal_hold: false,
    });
  });
});
