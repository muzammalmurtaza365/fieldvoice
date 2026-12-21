import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type SyntheticEvent, useState } from "react";

import { api, must, newKey, type Schemas } from "../api/client";
import { useStudy, useStudyIds } from "./Study";

type Study = Schemas["Study"];
type Question = Schemas["DraftQuestionRequest"];
type Draft = Pick<Study, "title" | "goal" | "audience" | "consent_text"> & {
  draft_questions: Question[];
  memory_enabled: boolean;
  payout_amount_minor: number;
  payout_currency: string;
};

const KIND_LABEL = {
  open: "Open answer",
  scale: "Scale 1 to 5",
  choice: "Choice",
} as const;

function draftOf(study: Study): Draft {
  return {
    title: study.title,
    goal: study.goal ?? "",
    audience: study.audience ?? "",
    consent_text: study.consent_text ?? "",
    draft_questions: study.draft_questions ?? [],
    memory_enabled: study.memory_enabled ?? false,
    payout_amount_minor: study.payout_amount_minor ?? 0,
    payout_currency: study.payout_currency ?? "USD",
  };
}

export function Builder() {
  const study = useStudy();
  if (!study.data) return null;
  // Starts again from the server's copy whenever that copy changes.
  return <Editor key={study.data.updated_at} study={study.data} />;
}

function Editor({ study }: { study: Study }) {
  const { orgId, studyId, path } = useStudyIds();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(() => draftOf(study));
  const [publishKey, setPublishKey] = useState(newKey);
  const dirty = JSON.stringify(draft) !== JSON.stringify(draftOf(study));
  const closed = study.status === "closed";

  const refresh = (saved?: Study) => {
    if (saved) queryClient.setQueryData(["study", orgId, studyId], saved);
    void queryClient.invalidateQueries({ queryKey: ["study", orgId, studyId] });
    void queryClient.invalidateQueries({ queryKey: ["studies", orgId] });
  };
  const save = useMutation({
    mutationFn: () =>
      must(
        api.PATCH("/api/v1/orgs/{org_id}/studies/{study_id}", {
          params: { path },
          body: draft,
        }),
      ),
    onSuccess: (saved) => {
      // Publishing after a change is a new request, not a retry of the last one.
      setPublishKey(newKey());
      refresh(saved);
    },
  });
  const publish = useMutation({
    mutationFn: () =>
      must(
        api.POST("/api/v1/orgs/{org_id}/studies/{study_id}/publish", {
          params: { path, header: { "Idempotency-Key": publishKey } },
        }),
      ),
    onSuccess: () => {
      setPublishKey(newKey());
      refresh();
    },
  });
  const close = useMutation({
    mutationFn: () =>
      must(
        api.POST("/api/v1/orgs/{org_id}/studies/{study_id}/close", {
          params: { path },
        }),
      ),
    onSuccess: refresh,
  });
  const suggest = useMutation({
    mutationFn: () =>
      must(
        api.POST("/api/v1/orgs/{org_id}/studies/{study_id}/suggestions", {
          params: { path },
          body: { count: 5 },
        }),
      ),
  });

  const setQuestions = (questions: Question[]) => {
    setDraft({ ...draft, draft_questions: questions });
  };
  const update = (index: number, change: Partial<Question>) => {
    setQuestions(draft.draft_questions.map((q, i) => (i === index ? { ...q, ...change } : q)));
  };
  const move = (index: number, by: number) => {
    const questions = [...draft.draft_questions];
    const [question] = questions.splice(index, 1);
    if (question) questions.splice(index + by, 0, question);
    setQuestions(questions);
  };

  return (
    <form
      onSubmit={(event: SyntheticEvent) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <fieldset disabled={closed}>
        <label>
          Title
          <input
            required
            maxLength={200}
            value={draft.title}
            onChange={(e) => {
              setDraft({ ...draft, title: e.target.value });
            }}
          />
        </label>
        <label>
          What do you want to learn?
          <textarea
            rows={2}
            value={draft.goal}
            onChange={(e) => {
              setDraft({ ...draft, goal: e.target.value });
            }}
          />
        </label>
        <label>
          Who will you talk to?
          <input
            value={draft.audience}
            onChange={(e) => {
              setDraft({ ...draft, audience: e.target.value });
            }}
          />
        </label>
        <label>
          Consent text, read before the first question
          <textarea
            rows={3}
            value={draft.consent_text}
            onChange={(e) => {
              setDraft({ ...draft, consent_text: e.target.value });
            }}
          />
        </label>
        <div className="row">
          <label>
            Payment per completed interview
            <input
              type="number"
              min={0}
              max={100}
              step={0.01}
              value={draft.payout_amount_minor / 100}
              onChange={(e) => {
                setDraft({
                  ...draft,
                  payout_amount_minor: Math.round(Number(e.target.value) * 100),
                });
              }}
            />
          </label>
          <label>
            Currency
            <input
              value={draft.payout_currency}
              maxLength={3}
              size={4}
              onChange={(e) => {
                setDraft({
                  ...draft,
                  payout_currency: e.target.value.toUpperCase(),
                });
              }}
            />
          </label>
          <label className="check grow">
            <input
              type="checkbox"
              checked={draft.memory_enabled}
              onChange={(e) => {
                setDraft({ ...draft, memory_enabled: e.target.checked });
              }}
            />
            Remember answers for this person’s next interview (they are asked for consent)
          </label>
        </div>

        <h2>Questions</h2>
        {draft.draft_questions.length === 0 && (
          <p className="muted">No questions yet. Add one, or ask for suggestions.</p>
        )}
        <ol className="questions">
          {draft.draft_questions.map((question, index) => (
            <li key={question.id ?? index} className="card">
              <label>
                <span className="sr-only">Question {index + 1}</span>
                <input
                  required
                  minLength={3}
                  maxLength={500}
                  value={question.text}
                  onChange={(e) => {
                    update(index, { text: e.target.value });
                  }}
                />
              </label>
              <div className="row">
                <label>
                  Answer
                  <select
                    value={question.kind}
                    onChange={(e) => {
                      const kind = e.target.value as Question["kind"];
                      update(index, {
                        kind,
                        options: kind === "choice" ? (question.options ?? ["", ""]) : undefined,
                      });
                    }}
                  >
                    {Object.entries(KIND_LABEL).map(([kind, label]) => (
                      <option key={kind} value={kind}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Follow-ups
                  <select
                    value={question.follow_ups ?? 1}
                    onChange={(e) => {
                      update(index, { follow_ups: Number(e.target.value) });
                    }}
                  >
                    {[0, 1, 2].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </label>
                <span className="spacer" />
                <button
                  type="button"
                  className="quiet"
                  disabled={index === 0}
                  onClick={() => {
                    move(index, -1);
                  }}
                  aria-label={`Move question ${String(index + 1)} up`}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="quiet"
                  disabled={index === draft.draft_questions.length - 1}
                  onClick={() => {
                    move(index, 1);
                  }}
                  aria-label={`Move question ${String(index + 1)} down`}
                >
                  ↓
                </button>
                <button
                  type="button"
                  className="quiet"
                  onClick={() => {
                    setQuestions(draft.draft_questions.filter((_, i) => i !== index));
                  }}
                  aria-label={`Remove question ${String(index + 1)}`}
                >
                  Remove
                </button>
              </div>
              {question.kind === "choice" && (
                <label>
                  Options, one per line
                  <textarea
                    rows={3}
                    value={(question.options ?? []).join("\n")}
                    onChange={(e) => {
                      update(index, { options: e.target.value.split("\n") });
                    }}
                  />
                </label>
              )}
            </li>
          ))}
        </ol>
        <div className="row">
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setQuestions([...draft.draft_questions, { text: "", kind: "open", follow_ups: 1 }]);
            }}
          >
            Add question
          </button>
          <button
            type="button"
            className="secondary"
            disabled={suggest.isPending}
            onClick={() => {
              suggest.mutate();
            }}
          >
            {suggest.isPending ? "Thinking…" : "Suggest questions"}
          </button>
        </div>
        {suggest.isError && <p role="alert">{suggest.error.message}</p>}
        {suggest.data && (
          <section aria-label="Suggested questions" className="suggestions">
            {suggest.data.map((s) => (
              <div key={s.text} className="row">
                <span className="grow">{s.text}</span>
                <span className="muted">{KIND_LABEL[s.kind]}</span>
                <button
                  type="button"
                  className="quiet"
                  disabled={draft.draft_questions.some((q) => q.text === s.text)}
                  onClick={() => {
                    setQuestions([...draft.draft_questions, { ...s, follow_ups: 1 }]);
                  }}
                >
                  Add
                </button>
              </div>
            ))}
          </section>
        )}
      </fieldset>

      {save.isError && <p role="alert">{save.error.message}</p>}
      {publish.isError && <p role="alert">{publish.error.message}</p>}
      {close.isError && <p role="alert">{close.error.message}</p>}
      <div className="actions">
        {!closed && (
          <button type="submit" disabled={!dirty || save.isPending}>
            {dirty ? "Save" : "Saved"}
          </button>
        )}
        {!closed && (
          <button
            type="button"
            className="secondary"
            disabled={dirty || publish.isPending || draft.draft_questions.length === 0}
            title={dirty ? "Save your changes first" : undefined}
            onClick={() => {
              publish.mutate();
            }}
          >
            {study.status === "live" ? "Publish changes" : "Publish"}
          </button>
        )}
        {study.status === "live" && (
          <button
            type="button"
            className="danger"
            disabled={close.isPending}
            onClick={() => {
              if (window.confirm("Close this study? No new interviews can start.")) close.mutate();
            }}
          >
            Close study
          </button>
        )}
      </div>
    </form>
  );
}
