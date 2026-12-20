import { useQuery } from "@tanstack/react-query";

import { api } from "../api/client";

async function fetchReadiness() {
  const { data, error } = await api.GET("/readyz");
  // A 503 has the same body as a 200 and says which part is down.
  const body = data ?? error;
  if (typeof body !== "object") throw new Error("Unexpected response from the API");
  return body;
}

/** Release and dependency health, for whoever is on call. */
export function Status() {
  const { data, isPending, isError } = useQuery({
    queryKey: ["readyz"],
    queryFn: fetchReadiness,
    refetchInterval: 10_000,
    retry: false,
  });

  return (
    <main className="narrow">
      <h1>FieldVoice</h1>
      <p>Voice interviews, with findings you can trace to a quote.</p>
      <section aria-label="System status" aria-live="polite">
        {isPending && <p>Checking the system…</p>}
        {isError && <p role="alert">The API cannot be reached.</p>}
        {data && !isError && (
          <dl>
            <dt>Version</dt>
            <dd>{data.version}</dd>
            <dt>Database</dt>
            <dd>{data.database ? "Working" : "Down"}</dd>
            <dt>Job queue</dt>
            <dd>{data.redis ? "Working" : "Down"}</dd>
          </dl>
        )}
      </section>
    </main>
  );
}
