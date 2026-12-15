/** Progress, errors, and the current simulation report. */
import { CircleAlert, ClipboardList, Clock3, Sparkles } from "lucide-react";
import type { ReactNode } from "react";
import type { Workspace } from "../hooks/use-workspace";
import { Report } from "./reports/report";
import { Stepper } from "./stepper";
import { ReportExports } from "./report-exports";
import { ReportShare } from "./report-share";
import { shortWait } from "./run-quota";
import { apiUrl } from "../lib/api-client";

const fieldLabels: Record<string, string> = {
  name: "Idea name",
  description: "Description",
  price_inr: "Price",
  price_usd: "Price (USD)",
  target_customer: "Audience",
  category: "Category",
  article: "Tutorial or article",
  level: "Topic level",
};

type Props = Pick<Workspace, "runHeading" | "runTitle" | "result" | "error" | "progress"
  | "loading" | "selectedId" | "reportMode" | "workspaceMode" | "reconnecting"
  | "submitting" | "viewingSavedRun" | "runId" | "liveEvents" | "canRun"
  | "signingOut" | "accessToken" | "fromResponseCache" | "canSubmit">
  & { testOffer?: Workspace["testOffer"]; replayOffer?: () => void; reportTools?: ReactNode };

/** Render the active run's progress, report, or submission error. */
export function CurrentRun({
  runHeading, runTitle, result, error, progress, loading,
  selectedId, reportMode, workspaceMode, reconnecting, submitting, viewingSavedRun,
  runId, liveEvents, canRun, signingOut, accessToken, fromResponseCache,
  canSubmit, testOffer, replayOffer, reportTools,
}: Props) {
  return (
    <section className="run-column" aria-labelledby="current-run-heading">
      <div className="run-heading"><div className="section-heading">
        <span className="icon-tile"><ClipboardList size={19} /></span>
        <div><h2 id="current-run-heading" ref={runHeading} tabIndex={-1}>Current run</h2><p>{runTitle || "Panel progress and findings"}</p></div>
      </div>
        {result && <span className="chip run-succeeded">Complete</span>}
        {error && <span className="chip run-failed">Needs attention</span>}
      </div>
      <Stepper progress={progress} loading={loading} failed={Boolean(error)}
        learners={(selectedId || loading || result ? reportMode : workspaceMode) === "learners"} />
      {(loading || error) && <div className="run-feedback">
        {loading && <div className="card loading-card" role="status">
          <p><Clock3 size={17} />{reconnecting ? "Reconnecting to your run…" : submitting
            ? reportMode === "learners" ? "Submitting your lesson…" : "Submitting your idea…" : progress?.queue
              ? `Queued, ${progress.queue.position} of ${progress.queue.total}, about ${Math.max(1, Math.ceil(progress.queue.estimated_wait_seconds / 60))} min`
              : viewingSavedRun && !progress ? "Opening saved run…" : "Your panel is working on the report…"}</p>
          <div className="skeleton" aria-hidden="true" /><div className="skeleton short" aria-hidden="true" />
        </div>}
        {error && <div className="card error-card" role="alert">
          <CircleAlert size={21} />
          <div><h3>We couldn’t show this report</h3><p>{error.message}</p>
            {error.retry_after_seconds != null && error.retry_after_seconds > 0 &&
              <p>Try again in {shortWait(error.retry_after_seconds)}.</p>}
            {error.fields && Object.keys(error.fields).length > 0 && <ul>
              {Object.entries(error.fields).map(([field, message]) => <li key={field}>{fieldLabels[field] ?? field} · {message}</li>)}
            </ul>}
          </div>
        </div>}
      </div>}
      {loading && runId && liveEvents?.run === runId && liveEvents.items.length > 0 &&
        <section className="card timeline" aria-labelledby="live-debate-heading">
          <div className="report-section-heading"><h3 id="live-debate-heading">Live panel</h3></div>
          <ol>{liveEvents.items.map((item) => item.kind !== "progress" && <li key={item.seq}>
            <div className="chat-message"><div><strong>{item.name}</strong>
              <span className="chip">{item.kind === "reaction" ? "Reaction" : `Round ${item.round}`}</span></div>
              <p>{item.text}</p></div>
          </li>)}</ol>
        </section>}
      {!loading && !error && !result && (workspaceMode === "learners" && canRun
        ? <div className="card learner-preview">
          <div className="section-heading"><span className="icon-tile"><Sparkles size={19} aria-hidden="true" /></span>
            <h3>What your report will show</h3></div>
          <dl>
            <div><dt>Comprehension</dt><dd>How many of the five readers understood the lesson.</dd></div>
            <div><dt>Flagged sentences</dt><dd>The exact wording readers found confusing and what lost them.</dd></div>
            <div><dt>Suggested rewrite</dt><dd>One clearer version of a confusing sentence.</dd></div>
          </dl>
        </div> : <div className="card empty-state">
          <div className="empty-icon"><Sparkles size={28} /></div>
          <h3>{canRun ? "Ready when you are" : "Your research workspace"}</h3>
          <p>{canRun ? "Run a simulation to see purchase intent, customer objections, and an offer you can test."
            : "Sign in to run a simulation and review your customer panel’s findings here."}</p>
        </div>)}
      {result && selectedId && canRun && !signingOut &&
        <ReportExports key={`exports-${selectedId}`} api={apiUrl} runId={selectedId} accessToken={accessToken} />}
      {result && reportTools}
      {result && <Report result={result} usage={result.ai_usage} comparison={result.offer_comparison}
        fromResponseCache={fromResponseCache}
        onTestOffer={replayOffer ?? (result.can_test_offer && canSubmit && selectedId && !loading && !signingOut ? testOffer : undefined)} />}
      {result?.share_available && selectedId && <ReportShare key={selectedId} api={apiUrl}
        runId={selectedId} accessToken={accessToken} />}
    </section>
  );
}
