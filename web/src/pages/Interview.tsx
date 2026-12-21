import { useMutation, useQuery } from "@tanstack/react-query";
import { type SyntheticEvent, useEffect, useRef, useState } from "react";
import { useParams } from "react-router";

import { api, ApiError, must, type Schemas } from "../api/client";

type Turn = Pick<Schemas["Turn"], "sequence" | "speaker" | "text">;

// The browser's own speech recognition, where it exists. Not in TypeScript's DOM types yet.
interface Recognition {
  lang: string;
  interimResults: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
}
type RecognitionClass = new () => Recognition;

function recognitionClass(): RecognitionClass | undefined {
  const scope = window as unknown as Record<string, RecognitionClass | undefined>;
  return scope.SpeechRecognition ?? scope.webkitSpeechRecognition;
}

function merge(turns: Turn[], more: Turn[]): Turn[] {
  const bySequence = new Map(turns.map((t) => [t.sequence, t]));
  for (const turn of more) bySequence.set(turn.sequence, turn);
  return [...bySequence.values()].sort((a, b) => a.sequence - b.sequence);
}

/** The page a participant opens from their invitation. No account: the link is the key. */
export function InterviewPage() {
  const token = useParams().token ?? "";
  const path = { token };
  // Turns seen since the page loaded; the server's copy fills in the rest.
  const [local, setTurns] = useState<Turn[]>([]);
  const [endedHere, setEnded] = useState(false);
  const [text, setText] = useState("");
  const bottom = useRef<HTMLLIElement>(null);
  const [readAloud, setReadAloud] = useState(false);
  const [listening, setListening] = useState(false);
  const spoken = useRef(0);
  const Recognizer = recognitionClass();

  const session = useQuery({
    queryKey: ["interview", token],
    queryFn: () => must(api.GET("/api/p/v1/interviews/{token}", { params: { path } })),
    retry: false,
  });
  const turns = merge(session.data?.turns ?? [], local);
  const ended = endedHere || session.data?.ended === true;
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [turns.length]);
  // Reads each new question aloud, once, when the participant asked for it.
  const lastAgent = turns.findLast((t) => t.speaker === "agent");
  useEffect(() => {
    if (!readAloud || !lastAgent || lastAgent.sequence <= spoken.current) return;
    spoken.current = lastAgent.sequence;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(lastAgent.text));
  }, [readAloud, lastAgent]);

  const listen = () => {
    if (!Recognizer) return;
    const recognition = new Recognizer();
    recognition.lang = "en";
    recognition.interimResults = false;
    // What was heard goes into the box, so the participant checks it before sending.
    recognition.onresult = (event) => {
      const heard = event.results[0]?.[0]?.transcript ?? "";
      setText((current) => (current ? `${current} ${heard}` : heard));
    };
    recognition.onerror = () => {
      setListening(false);
    };
    recognition.onend = () => {
      setListening(false);
    };
    setListening(true);
    recognition.start();
  };

  const start = useMutation({
    mutationFn: () => must(api.POST("/api/p/v1/interviews/{token}", { params: { path } })),
    onSuccess: (data) => {
      setTurns((current) => merge(current, data.turns));
      setEnded(data.ended);
    },
  });
  const reply = useMutation({
    // Sending the same reply after the same turn twice gives the same answer, so a retry is safe.
    mutationFn: (body: { after: number; text: string }) =>
      must(
        api.POST("/api/p/v1/interviews/{token}/reply", {
          params: { path },
          body,
        }),
      ),
    onMutate: (body) => {
      setTurns((current) =>
        merge(current, [{ sequence: body.after + 1, speaker: "participant", text: body.text }]),
      );
    },
    onSuccess: (data) => {
      setText("");
      setTurns((current) => merge(current, data.turns));
      setEnded(data.ended);
    },
    onError: (error, body) => {
      // The text stays in the box; sending it again after the same turn is safe.
      setTurns((current) => current.filter((t) => t.sequence <= body.after));
      // Out of step with the server (another tab, or a lost response): show what it has.
      if (error instanceof ApiError && (error.status === 409 || error.status === 410)) {
        void session.refetch();
      }
    },
  });
  const optOut = useMutation({
    mutationFn: () => must(api.POST("/api/p/v1/interviews/{token}/opt-out", { params: { path } })),
    onSuccess: () => {
      setEnded(true);
    },
  });

  if (session.isPending) return <main className="narrow">Loading…</main>;
  if (session.isError) {
    return (
      <main className="narrow">
        <h1>Interview</h1>
        <p role="alert">
          {session.error instanceof ApiError && session.error.status === 404
            ? "This link is not valid. Check that you copied all of it."
            : session.error.message}
        </p>
      </main>
    );
  }

  const last = turns.at(-1);
  const send = (event: SyntheticEvent) => {
    event.preventDefault();
    const answer = text.trim();
    if (answer && last) reply.mutate({ after: last.sequence, text: answer });
  };
  const failed = reply.isError && !(reply.error instanceof ApiError && reply.error.status === 409);

  return (
    <main className="narrow interview">
      <p className="muted">{session.data.organization}</p>
      <h1>{session.data.study}</h1>

      {turns.length === 0 && !ended && (
        <section>
          <p>
            This is a short research interview. You can answer in your own words, and stop at any
            time.
          </p>
          <button
            type="button"
            disabled={start.isPending}
            onClick={() => {
              start.mutate();
            }}
          >
            Start the interview
          </button>
          {start.isError && <p role="alert">{start.error.message}</p>}
        </section>
      )}

      <ol className="chat" aria-live="polite">
        {turns.map((turn) => (
          <li key={turn.sequence} className={turn.speaker}>
            {turn.text}
          </li>
        ))}
        {reply.isPending && <li className="agent typing">…</li>}
        <li ref={bottom} className="end" aria-hidden />
      </ol>

      {turns.length > 0 && !ended && "speechSynthesis" in window && (
        <div className="voice">
          <label className="check">
            <input
              type="checkbox"
              checked={readAloud}
              onChange={(e) => {
                setReadAloud(e.target.checked);
                if (!e.target.checked) window.speechSynthesis.cancel();
              }}
            />
            Read questions aloud
          </label>
          {Recognizer && (
            <button type="button" className="quiet" disabled={listening} onClick={listen}>
              {listening ? "Listening…" : "Answer by voice"}
            </button>
          )}
          {Recognizer && <span className="muted">Uses your browser’s speech service.</span>}
        </div>
      )}
      {turns.length > 0 && !ended && (
        <form onSubmit={send} className="composer">
          <label className="grow">
            <span className="sr-only">Your answer</span>
            <textarea
              rows={2}
              maxLength={5000}
              value={text}
              readOnly={reply.isPending}
              placeholder="Type your answer"
              onChange={(e) => {
                setText(e.target.value);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) send(e);
              }}
            />
          </label>
          <button type="submit" disabled={reply.isPending || !text.trim()}>
            {failed ? "Try again" : "Send"}
          </button>
        </form>
      )}
      {failed && <p role="alert">Your answer was not sent: {reply.error.message}</p>}
      {ended && <p className="muted">This interview has ended. You can close this page.</p>}

      {!optOut.isSuccess && session.data.status !== "opted_out" && (
        <p className="opt-out">
          <button
            type="button"
            className="link"
            disabled={optOut.isPending}
            onClick={() => {
              if (window.confirm("Stop all contact about this and future studies?")) {
                optOut.mutate();
              }
            }}
          >
            Don’t contact me again
          </button>
        </p>
      )}
      {(optOut.isSuccess || session.data.status === "opted_out") && (
        <p role="status">You won’t be contacted again.</p>
      )}
      {optOut.isError && <p role="alert">{optOut.error.message}</p>}
    </main>
  );
}
