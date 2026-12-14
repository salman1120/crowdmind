/** Display for the service health and capacity snapshot. */
import { AccuracyDetails } from "./accuracy-details";
import { PublicPageHeader } from "./public-page-header";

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
  return <main className="public-page">
    <PublicPageHeader title="System status" description="API availability, simulation capacity, and model usage." />
    <section className="card status-overview" aria-label="API health" aria-live="polite">
      <span className={snapshot ? "status-indicator operational" : failed ? "status-indicator unavailable" : "status-indicator"} aria-hidden="true" />
      <div>
        <h2>{snapshot ? "API operational" : failed ? "API status is unavailable." : "Checking API status…"}</h2>
        {snapshot && <p>Version <code>{snapshot.version}</code></p>}
      </div>
    </section>
    {snapshot && <div className="status-details">
      <section className="card status-section" aria-labelledby="simulation-capacity">
        <h2 id="simulation-capacity">Simulation capacity</h2>
        <dl className="status-metrics">
          <div><dt>Live mode</dt><dd>{snapshot.live_mode ? "On" : "Off"}</dd></div>
          <div><dt>Runs in progress</dt><dd>{snapshot.active_runs} of {snapshot.max_active_runs}</dd></div>
          <div><dt>Runs today (UTC)</dt><dd>{snapshot.runs_today_utc ?? "Unavailable"}</dd></div>
          {snapshot.live_admissions_remaining !== undefined && <div><dt>Live admissions left (24 h)</dt><dd>{snapshot.live_admissions_remaining ?? "Unavailable"}</dd></div>}
        </dl>
      </section>
      <section className="card status-section" aria-labelledby="model-providers">
        <h2 id="model-providers">Model providers</h2>
        <dl className="status-rows">
          {snapshot.workers_ai_configured !== undefined && <div><dt>Workers AI backup</dt><dd>{snapshot.workers_ai_configured ? "Configured" : "Off"}</dd></div>}
          <div><dt>Gemini startup check</dt><dd>{snapshot.gemini_healthy ? "Passed" : snapshot.gemini_configured ? snapshot.gemini_healthy === false ? "Failed" : "Configured" : "Off"}</dd></div>
        </dl>
        {snapshot.models.length > 0 && <>
          <h3>Groq token usage (24 h)</h3>
          <dl className="status-rows">{snapshot.models.map(({ model, daily_token_percent }) =>
            <div key={model}><dt>{model}</dt><dd>{daily_token_percent === null ? "Unavailable" : `${daily_token_percent}% of free limit`}</dd></div>
          )}</dl>
        </>}
      </section>
    </div>}
    <AccuracyDetails />
  </main>;
}
