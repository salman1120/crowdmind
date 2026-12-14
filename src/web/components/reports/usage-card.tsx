/** Owner-visible AI usage in a finished report. */
import type { AIUsage, UsageCounts } from "../../types/reports";

/** Render safe model usage totals and per-step metrics. */
export function UsageCard({ usage }: { usage: AIUsage }) {
  const count = (value: number, row: UsageCounts) =>
    row.model_calls > 0 && row.calls_with_usage === 0 && value === 0 ? "—" : value.toLocaleString("en-IN");
  return <section className="card ai-usage" aria-labelledby="ai-usage-heading">
    <div className="report-section-heading">
      <h3 id="ai-usage-heading">AI usage</h3>
      {usage.mode === "mock" && <span className="chip">Mock</span>}
    </div>
    <dl className="usage-totals">
      <div><dt>Input tokens</dt><dd>{count(usage.input_tokens, usage)}</dd></div>
      <div><dt>Output tokens</dt><dd>{count(usage.output_tokens, usage)}</dd></div>
      <div><dt>Model calls</dt><dd>{usage.model_calls}</dd></div>
      <div><dt>Retries</dt><dd>{usage.validation_retries + usage.transport_retries}</dd></div>
      <div><dt>Run time</dt><dd>{usage.mode === "mock" ? "0 s" : `${(usage.duration_ms / 1000).toFixed(2)} s`}</dd></div>
    </dl>
    {usage.mode === "live" && <p className="muted">
      Workers AI {usage.steps.some((row) => row.provider === "workers_ai") ? "used" : "idle"}. Gemini backup {usage.gemini_used ? "used" : "idle"}. {usage.validation_retries} validation and {usage.transport_retries} transport retries.
    </p>}
    {usage.calls_with_usage < usage.model_calls && <p className="muted">
      Token counts reported for {usage.calls_with_usage} of {usage.model_calls} calls.
    </p>}
    {usage.steps.length > 0 && <div className="usage-table" role="region" aria-label="AI usage by step and model" tabIndex={0}>
      <table aria-label="Provider usage">
        <thead><tr><th scope="col">Step</th><th scope="col">Model</th><th scope="col">Input</th><th scope="col">Output</th><th scope="col">Calls</th></tr></thead>
        <tbody>{usage.steps.map((row) => <tr key={`${row.step}/${row.provider}/${row.model}`}>
          <th scope="row">{row.step.replaceAll("_", " ")}</th>
          <td>{row.model}<small className="muted">{({ groq: "Groq", workers_ai: "Workers AI", gemini: "Gemini" })[row.provider]}</small></td>
          <td>{count(row.input_tokens, row)}</td><td>{count(row.output_tokens, row)}</td><td>{row.model_calls}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}
