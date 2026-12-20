import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api, must, type Schemas } from "../api/client";
import { useStudyIds } from "./Study";

type Findings = Schemas["Findings"];

function Counts({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0);
  return (
    <dl className="bars">
      {Object.entries(counts).map(([answer, n]) => (
        <div key={answer}>
          <dt>{answer}</dt>
          <dd>
            <span className="bar" style={{ width: `${String((100 * n) / total)}%` }} />
            <span>{n}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function FindingsPage() {
  const { orgId, studyId, path } = useStudyIds();
  const queryClient = useQueryClient();
  const queryKey = ["findings", orgId, studyId];
  const findings = useQuery({
    queryKey,
    queryFn: () =>
      must(api.GET("/api/v1/orgs/{org_id}/studies/{study_id}/findings", { params: { path } })),
    // While an analysis runs, look again every few seconds.
    refetchInterval: (query) => (query.state.data?.status === "pending" ? 3000 : false),
  });
  const refresh = useMutation({
    mutationFn: () =>
      must(api.POST("/api/v1/orgs/{org_id}/studies/{study_id}/findings", { params: { path } })),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey });
    },
  });

  if (findings.isPending) return <p>Loading…</p>;
  if (findings.isError) return <p role="alert">{findings.error.message}</p>;
  const data: Findings = findings.data;
  const base = `/o/${orgId}/studies/${studyId}`;

  return (
    <>
      <div className="row">
        <p className="grow">
          {data.interview_count} completed interview{data.interview_count === 1 ? "" : "s"}.
        </p>
        <a className="button secondary" href={`/api/v1/orgs/${orgId}/studies/${studyId}/export.csv`}>
          Export answers (CSV)
        </a>
        <button
          type="button"
          disabled={refresh.isPending || data.status === "pending" || data.interview_count === 0}
          onClick={() => {
            refresh.mutate();
          }}
        >
          {data.status === "pending" ? "Analysing…" : "Analyse answers"}
        </button>
      </div>
      {refresh.isError && <p role="alert">{refresh.error.message}</p>}
      {data.status === "failed" && (
        <p role="alert">The last analysis failed. Try again in a few minutes.</p>
      )}
      {data.hidden_small_groups > 0 && (
        <p className="muted">
          {data.hidden_small_groups} theme{data.hidden_small_groups === 1 ? " is" : "s are"} hidden
          because fewer than 5 people mentioned {data.hidden_small_groups === 1 ? "it" : "them"}.
          This protects participants from being identified.
        </p>
      )}

      {data.questions.map((question) => {
        const themes = data.themes.filter((t) => t.question_id === question.id);
        const scale = data.scales[question.id ?? ""];
        const choice = data.choices[question.id ?? ""];
        return (
          <section key={question.id} className="finding">
            <h2>{question.text}</h2>
            {scale && <Counts counts={scale} />}
            {choice && <Counts counts={choice} />}
            {question.kind === "open" && themes.length === 0 && (
              <p className="muted">
                {data.status === "done" ? "No themes shared by 5 or more people." : "Not analysed yet."}
              </p>
            )}
            {themes.map((theme) => (
              <article key={theme.title} className="card">
                <h3>
                  {theme.title} <span className="muted">· {theme.interview_count} interviews</span>
                </h3>
                <p>{theme.summary}</p>
                {theme.evidence.map((e) => (
                  <blockquote key={`${e.interview_id}-${String(e.turn_sequence)}`}>
                    “{e.quote}”{" "}
                    <Link to={`${base}/interviews/${e.interview_id}#turn-${String(e.turn_sequence)}`}>
                      Source
                    </Link>
                  </blockquote>
                ))}
              </article>
            ))}
          </section>
        );
      })}
    </>
  );
}

export function TranscriptPage() {
  const { orgId, studyId, path } = useStudyIds();
  const interviewId = useParams().interviewId ?? "";
  const transcript = useQuery({
    queryKey: ["transcript", orgId, studyId, interviewId],
    queryFn: () =>
      must(
        api.GET("/api/v1/orgs/{org_id}/studies/{study_id}/interviews/{interview_id}", {
          params: { path: { ...path, interview_id: interviewId } },
        }),
      ),
  });
  if (transcript.isPending) return <p>Loading…</p>;
  if (transcript.isError) return <p role="alert">{transcript.error.message}</p>;
  return (
    <>
      <p className="muted">
        Consent {transcript.data.consent_given ? "given" : "not given"}. Opening a transcript is
        recorded in the audit log.
      </p>
      <ol className="chat">
        {transcript.data.turns.map((turn) => (
          <li key={turn.sequence} id={`turn-${String(turn.sequence)}`} className={turn.speaker}>
            {turn.text}
          </li>
        ))}
      </ol>
    </>
  );
}
