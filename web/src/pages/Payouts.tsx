import { useQuery } from "@tanstack/react-query";

import { api, must } from "../api/client";
import { useStudy, useStudyIds } from "./Study";

export const PAYOUT_STATUS: Record<string, string> = {
  blocked: "Not eligible",
  held: "Held",
  reserved: "Reserved",
  submitting: "Sending",
  submitted: "Sent",
  paid: "Paid",
  failed: "Failed",
  unknown: "Checking",
};

const LEDGER: Record<string, string> = {
  reserve: "Reserved",
  submit: "Sent to provider",
  paid: "Confirmed paid",
  release: "Released",
};

export function money(minor: number, currency: string): string {
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency,
  }).format(minor / 100);
}

export function PayoutsPage() {
  const { orgId, studyId, path } = useStudyIds();
  const study = useStudy();
  const payouts = useQuery({
    queryKey: ["payouts", orgId, studyId],
    queryFn: () =>
      must(
        api.GET("/api/v1/orgs/{org_id}/studies/{study_id}/payouts", {
          params: { path },
        }),
      ),
    refetchInterval: 10_000,
  });

  if (payouts.isPending) return <p>Loading…</p>;
  if (payouts.isError) return <p role="alert">{payouts.error.message}</p>;
  const currency = study.data?.payout_currency ?? "USD";
  const { ledger, last_reconciliation: run } = payouts.data;

  return (
    <>
      {study.data?.payout_amount_minor === 0 && (
        <p className="muted">
          This study pays nothing. Set an amount under Questions to pay each completed interview.
        </p>
      )}
      {payouts.data.paused && (
        <p role="alert">
          Payouts are paused: the last reconciliation with the provider found a mismatch. New
          payouts are held until someone resolves it.
        </p>
      )}
      <section className="cards">
        {ledger.length === 0 && <p className="muted">No money has moved yet.</p>}
        {ledger.map((row) => (
          <div key={row.kind} className="card stat">
            <span className="muted">{LEDGER[row.kind] ?? row.kind}</span>
            <strong>{money(row.amount_minor, currency)}</strong>
            <span className="muted">
              {row.entries} {row.entries === 1 ? "entry" : "entries"}
            </span>
          </div>
        ))}
        <div className="card stat">
          <span className="muted">Last reconciliation</span>
          <strong>{run ? (run.status === "matched" ? "Matched" : "Mismatch") : "Not yet"}</strong>
          {run && (
            <span className="muted">
              {run.checked} checked, {new Date(run.created_at).toLocaleString()}
            </span>
          )}
        </div>
      </section>
      {payouts.data.payouts.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Reference</th>
              <th>Amount</th>
              <th>Status</th>
              <th>Why</th>
            </tr>
          </thead>
          <tbody>
            {payouts.data.payouts.map((p) => (
              <tr key={p.id}>
                <td>
                  <code>{p.reference}</code>
                </td>
                <td>{money(p.amount_minor, p.currency)}</td>
                <td>
                  <span className={`pill payout-${p.status}`}>
                    {PAYOUT_STATUS[p.status] ?? p.status}
                  </span>
                </td>
                <td className="muted">{p.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
