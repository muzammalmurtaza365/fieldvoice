import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";
import { useParams } from "react-router";

import { api, must } from "../api/client";

const DELETION_STATUS: Record<string, string> = {
  pending: "Deleting",
  verifying: "Deleted, checking again tomorrow",
  done: "Deleted and verified",
  failed: "Check failed: data was found",
};
const REASON: Record<string, string> = {
  request: "Requested",
  retention: "Retention period",
  replay: "Repeated after restore",
};

function Settings({ orgId }: { orgId: string }) {
  const path = { org_id: orgId };
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: ["data-settings", orgId],
    queryFn: () => must(api.GET("/api/v1/orgs/{org_id}/data-settings", { params: { path } })),
  });
  const [edit, setEdit] = useState<{
    retention_days: number;
    legal_hold: boolean;
  } | null>(null);
  const save = useMutation({
    mutationFn: (body: { retention_days: number; legal_hold: boolean }) =>
      must(
        api.PATCH("/api/v1/orgs/{org_id}/data-settings", {
          params: { path },
          body,
        }),
      ),
    onSuccess: (data) => {
      setEdit(null);
      queryClient.setQueryData(["data-settings", orgId], data);
    },
  });
  if (!settings.data) return settings.isError ? <p role="alert">{settings.error.message}</p> : null;
  const value = edit ?? {
    retention_days: settings.data.retention_days,
    legal_hold: settings.data.legal_hold ?? false,
  };
  return (
    <form
      className="card"
      onSubmit={(event: SyntheticEvent) => {
        event.preventDefault();
        save.mutate(value);
      }}
    >
      <h2>Retention</h2>
      <p className="muted">
        Participants with no interview activity for this long are deleted from every store,
        automatically. A legal hold pauses this.
      </p>
      <div className="row">
        <label>
          Keep data for (days)
          <input
            type="number"
            min={30}
            max={3650}
            value={value.retention_days}
            onChange={(e) => {
              setEdit({ ...value, retention_days: Number(e.target.value) });
            }}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={value.legal_hold}
            onChange={(e) => {
              setEdit({ ...value, legal_hold: e.target.checked });
            }}
          />
          Legal hold
        </label>
        <button type="submit" disabled={edit === null || save.isPending}>
          Save
        </button>
      </div>
      {save.isError && <p role="alert">{save.error.message}</p>}
    </form>
  );
}

export function DataPage() {
  const orgId = useParams().orgId ?? "";
  const deletions = useQuery({
    queryKey: ["deletions", orgId],
    queryFn: () =>
      must(
        api.GET("/api/v1/orgs/{org_id}/deletions", {
          params: { path: { org_id: orgId } },
        }),
      ),
    refetchInterval: 5_000,
  });
  return (
    <>
      <h1>Data and privacy</h1>
      <Settings orgId={orgId} />
      <h2>Deletions</h2>
      <p className="muted">
        Each deletion clears PostgreSQL, the analytics warehouse, recordings and the phone provider,
        then counts what is left in every store. The count runs again a day later to catch a late
        export.
      </p>
      {deletions.isError && <p role="alert">{deletions.error.message}</p>}
      {deletions.data?.length === 0 && <p className="muted">No deletions yet.</p>}
      {deletions.data && deletions.data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Requested</th>
              <th>Reason</th>
              <th>Status</th>
              <th>Rows left after the last check</th>
            </tr>
          </thead>
          <tbody>
            {deletions.data.map((d) => {
              const counts = Object.entries(d.remaining as Record<string, number>);
              const left = counts.filter(([, n]) => n > 0);
              return (
                <tr key={d.id}>
                  <td>{new Date(d.created_at).toLocaleString()}</td>
                  <td>{REASON[d.reason] ?? d.reason}</td>
                  <td>
                    <span className={`pill deletion-${d.status}`}>
                      {DELETION_STATUS[d.status] ?? d.status}
                    </span>
                  </td>
                  <td>
                    {counts.length === 0 && <span className="muted">Not checked yet</span>}
                    {counts.length > 0 && left.length === 0 && (
                      <span>
                        0 in {counts.length} places ({d.checks}{" "}
                        {d.checks === 1 ? "check" : "checks"})
                      </span>
                    )}
                    {left.map(([store, n]) => (
                      <div key={store} role="alert">
                        {store}: {n}
                      </div>
                    ))}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </>
  );
}
