import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";
import { Link } from "react-router";

import { api, must, newKey } from "../api/client";
import { useStudy, useStudyIds } from "./Study";

export const INTERVIEW_STATUS: Record<string, string> = {
  invited: "Invited",
  in_progress: "In progress",
  completed: "Completed",
  declined: "Declined consent",
  stopped: "Stopped",
  opted_out: "Opted out",
  flagged: "Needs follow-up",
};

export function Participants() {
  const { orgId, studyId, path } = useStudyIds();
  const study = useStudy();
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [region, setRegion] = useState("US");
  const [key, setKey] = useState(newKey);
  const [copied, setCopied] = useState<string | null>(null);

  const participants = useQuery({
    queryKey: ["participants", orgId, studyId],
    queryFn: () =>
      must(
        api.GET("/api/v1/orgs/{org_id}/studies/{study_id}/participants", { params: { path } }),
      ),
  });
  const upload = useMutation({
    mutationFn: (chosen: File) =>
      must(
        api.POST("/api/v1/orgs/{org_id}/studies/{study_id}/participants/import", {
          params: { path, header: { "Idempotency-Key": key } },
          body: { file: chosen.name, region },
          // The contract describes the file by name; the request sends the file itself.
          bodySerializer: (body) => {
            const form = new FormData();
            form.set("file", chosen);
            form.set("region", body.region);
            return form;
          },
        }),
      ),
    onSuccess: () => {
      setKey(newKey());
      void queryClient.invalidateQueries({ queryKey: ["participants", orgId, studyId] });
      void queryClient.invalidateQueries({ queryKey: ["studies", orgId] });
    },
  });

  if (study.data?.status === "draft") {
    return <p className="muted">Publish the study before inviting participants.</p>;
  }
  return (
    <>
      <form
        className="card"
        onSubmit={(event: SyntheticEvent) => {
          event.preventDefault();
          if (file) upload.mutate(file);
        }}
      >
        <h2>Invite participants</h2>
        <p className="muted">
          A CSV file with a <code>phone</code> or <code>email</code> column, and optionally{" "}
          <code>name</code> and <code>external_ref</code>. Anyone who has opted out is skipped.
        </p>
        <div className="row">
          <label className="grow">
            CSV file
            <input
              type="file"
              accept=".csv,text/csv"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setKey(newKey());
                upload.reset();
              }}
            />
          </label>
          <label>
            Country for local numbers
            <input
              value={region}
              maxLength={2}
              size={3}
              onChange={(e) => {
                setRegion(e.target.value.toUpperCase());
                setKey(newKey());
              }}
            />
          </label>
          <button type="submit" disabled={!file || upload.isPending}>
            {upload.isPending ? "Importing…" : "Import"}
          </button>
        </div>
        {upload.isError && <p role="alert">{upload.error.message}</p>}
        {upload.data && (
          <div role="status">
            <p>
              {upload.data.invited} invited, {upload.data.created} new,{" "}
              {upload.data.already_known} already known.
            </p>
            {upload.data.skipped.length > 0 && (
              <details open>
                <summary>{upload.data.skipped.length} rows skipped</summary>
                <ul>
                  {upload.data.skipped.map((row) => (
                    <li key={row.line}>
                      Line {row.line}: {row.reason}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}
      </form>

      {participants.isError && <p role="alert">{participants.error.message}</p>}
      {participants.data?.length === 0 && <p className="muted">No participants yet.</p>}
      {participants.data && participants.data.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Participant</th>
              <th>Status</th>
              <th>Interview link</th>
            </tr>
          </thead>
          <tbody>
            {participants.data.map((p) => (
              <tr key={p.interview_id}>
                <td>
                  {p.name || p.external_ref || <span className="muted">No name</span>}
                </td>
                <td>
                  {p.status === "invited" || p.status === "in_progress" ? (
                    INTERVIEW_STATUS[p.status]
                  ) : (
                    <Link to={`/o/${orgId}/studies/${studyId}/interviews/${p.interview_id}`}>
                      {INTERVIEW_STATUS[p.status] ?? p.status}
                    </Link>
                  )}
                </td>
                <td>
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => {
                      void navigator.clipboard.writeText(p.link).then(() => {
                        setCopied(p.interview_id);
                      });
                    }}
                  >
                    {copied === p.interview_id ? "Copied" : "Copy link"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
