import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, must, newKey } from "../api/client";

export const STATUS_LABEL: Record<string, string> = {
  draft: "Draft",
  live: "Live",
  closed: "Closed",
};

export function Studies() {
  const orgId = useParams().orgId ?? "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  // One key per attempt: a retry after a lost response cannot create a second study.
  const [key, setKey] = useState(newKey);

  const studies = useQuery({
    queryKey: ["studies", orgId],
    queryFn: () =>
      must(api.GET("/api/v1/orgs/{org_id}/studies", { params: { path: { org_id: orgId } } })),
  });
  const create = useMutation({
    mutationFn: () =>
      must(
        api.POST("/api/v1/orgs/{org_id}/studies", {
          params: { path: { org_id: orgId }, header: { "Idempotency-Key": key } },
          body: { title },
        }),
      ),
    onSuccess: (study) => {
      setKey(newKey());
      void queryClient.invalidateQueries({ queryKey: ["studies", orgId] });
      void navigate(`/o/${orgId}/studies/${study.id}`);
    },
  });

  return (
    <>
      <h1>Studies</h1>
      <form
        className="inline"
        onSubmit={(event: SyntheticEvent) => {
          event.preventDefault();
          create.mutate();
        }}
      >
        <label className="grow">
          <span className="sr-only">New study title</span>
          <input
            placeholder="New study title, e.g. Why customers cancel"
            required
            maxLength={200}
            value={title}
            onChange={(e) => {
              setTitle(e.target.value);
              setKey(newKey());
            }}
          />
        </label>
        <button type="submit" disabled={create.isPending}>
          Create study
        </button>
      </form>
      {create.isError && <p role="alert">{create.error.message}</p>}

      {studies.isPending && <p>Loading…</p>}
      {studies.isError && <p role="alert">{studies.error.message}</p>}
      {studies.data?.length === 0 && <p className="muted">No studies yet. Create the first one.</p>}
      {studies.data && studies.data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Study</th>
              <th>Status</th>
              <th className="num">Completed</th>
              <th className="num">Invited</th>
            </tr>
          </thead>
          <tbody>
            {studies.data.map((study) => (
              <tr key={study.id}>
                <td>
                  <Link to={`/o/${orgId}/studies/${study.id}`}>{study.title}</Link>
                </td>
                <td>
                  <span className={`pill ${study.status}`}>{STATUS_LABEL[study.status]}</span>
                </td>
                <td className="num">{study.counts.completed ?? 0}</td>
                <td className="num">
                  {Object.values(study.counts).reduce((sum, n) => sum + n, 0)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
