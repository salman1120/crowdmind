/** Display for the service health and capacity snapshot. */
export type StatusSnapshot = {
  api_health: "ok";
  version: string;
  live_mode: boolean;
  active_runs: number;
  max_active_runs: number;
  runs_today_utc: number | null;
  live_admissions_remaining?: number | null;
  models: { model: string; daily_token_percent: number | null }[];
  gemini_configured: boolean;
  gemini_healthy?: boolean;
  workers_ai_configured?: boolean;
};

/** Render a public status snapshot or the supplied failure state. */
export function StatusView({ snapshot, failed = false }: { snapshot: StatusSnapshot | null; failed?: boolean }) {
  return <main className="privacy-page">
    <section className="card" aria-labelledby="status-heading">
      <h1 id="status-heading">System status</h1>
      {!snapshot ? <p role="status">{failed ? "API status is unavailable." : "Checking API status…"}</p> : <>
        <dl className="usage-totals">
          <div><dt>API health</dt><dd>Operational</dd></div>
          <div><dt>Version</dt><dd>{snapshot.version}</dd></div>
          <div><dt>Live mode</dt><dd>{snapshot.live_mode ? "On" : "Off"}</dd></div>
          <div><dt>Runs in progress</dt><dd>{snapshot.active_runs} of {snapshot.max_active_runs}</dd></div>
          <div><dt>Runs today (UTC)</dt><dd>{snapshot.runs_today_utc ?? "Unavailable"}</dd></div>
          {snapshot.workers_ai_configured !== undefined && <div><dt>Workers AI backup</dt><dd>{snapshot.workers_ai_configured ? "Configured" : "Off"}</dd></div>}
          {snapshot.live_admissions_remaining !== undefined && <div><dt>Live admissions left (24 h)</dt><dd>{snapshot.live_admissions_remaining ?? "Unavailable"}</dd></div>}
          <div><dt>Gemini startup check</dt><dd>{snapshot.gemini_healthy ? "Passed" : snapshot.gemini_configured ? snapshot.gemini_healthy === false ? "Failed" : "Configured" : "Off"}</dd></div>
        </dl>
        <h2>Groq token usage over the last 24 hours</h2>
        <dl className="usage-totals">{snapshot.models.map(({ model, daily_token_percent }) =>
          <div key={model}><dt>{model}</dt><dd>{daily_token_percent === null ? "Unavailable" : `${daily_token_percent}% of free limit`}</dd></div>
        )}</dl>
      </>}
    </section>
  </main>;
}
