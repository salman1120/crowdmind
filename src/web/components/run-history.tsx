/** Saved runs with retry, reopen, and delete controls. */
import { CircleAlert, History, Trash2 } from "lucide-react";
import type { Workspace } from "../hooks/use-workspace";
import { PendingButton } from "./pending-button";

const historyDate = new Intl.DateTimeFormat("en-IN", {
  day: "numeric", month: "short", timeZone: "Asia/Kolkata",
});

type Props = Pick<Workspace, "historyHeading" | "historyError" | "retryingHistory" | "setRetryingHistory" | "setHistoryRevision"
  | "history" | "loading" | "selectedId" | "openRun" | "submitting"
  | "setDeleteError" | "setDeleteTarget" | "deleteDialog" | "deletingRun" | "deleteTarget"
  | "deleteError" | "deleteRun">;

/** Render saved runs with actions to reopen or delete them. */
export function RunHistory({
  historyHeading, historyError, retryingHistory, setRetryingHistory, setHistoryRevision, history,
  loading, selectedId, openRun, submitting, setDeleteError, setDeleteTarget,
  deleteDialog, deletingRun, deleteTarget, deleteError, deleteRun,
}: Props) {
  return (
    <section className="card history-card" aria-labelledby="history-heading">
      <div className="section-heading"><span className="icon-tile"><History size={18} /></span>
        <div><h2 id="history-heading" ref={historyHeading} tabIndex={-1}>Run history</h2><p>Your eight most recent simulations.</p></div>
      </div>
      {historyError ? <div className="history-retry">
        <p className="muted" role="status">{retryingHistory ? "Loading history…" : "Couldn’t load your run history."}</p>
        <PendingButton pending={retryingHistory}
          onClick={() => {
            setRetryingHistory(true);
            setHistoryRevision((revision) => revision + 1);
          }}>Retry loading history</PendingButton>
      </div> : !history ? <p className="muted" role="status">Loading history…</p>
        : history.length === 0 ? <p className="muted history-empty">Your runs will appear here.</p>
        : <ul className="history-list">{history.map((run) => (
          <li key={run.id}><button type="button" className="history-row" disabled={loading}
            aria-pressed={selectedId === run.id} onClick={() => openRun(run)}>
            <span><strong>{run.idea_name}</strong><small>{historyDate.format(new Date(run.created_at))}{run.display_price && ` · ${run.display_price}`}</small></span>
            <span className={`chip run-${run.status}`}>
              {{ succeeded: "Complete", failed: "Failed", queued: "Queued", running: "Running" }[run.status]}
            </span>
          </button>
          <button className="button history-delete" type="button" disabled={submitting}
            aria-label={`Delete ${run.idea_name}`} title="Delete simulation" onClick={() => {
              setDeleteError("");
              setDeleteTarget(run);
            }}><Trash2 size={17} aria-hidden="true" /></button></li>
        ))}</ul>}
      <dialog className="card delete-dialog" ref={deleteDialog} aria-labelledby="delete-run-heading"
        aria-describedby="delete-run-description" onCancel={(event) => {
          event.preventDefault();
          if (!deletingRun) setDeleteTarget(null);
        }}>
        <div className="section-heading">
          <span className="icon-tile"><CircleAlert size={19} aria-hidden="true" /></span>
          <h2 id="delete-run-heading">Delete this simulation?</h2>
        </div>
        <p id="delete-run-description">
          This permanently removes {deleteTarget?.idea_name} and its saved report.
        </p>
        {deleteError && <p className="delete-error" role="alert">{deleteError}</p>}
        <div className="quota-actions">
          <button className="button secondary" type="button" disabled={deletingRun}
            onClick={() => setDeleteTarget(null)}>Cancel</button>
          <PendingButton className="button danger" pending={deletingRun}
            onClick={() => { void deleteRun(); }}>
            <Trash2 size={15} aria-hidden="true" />
            {deletingRun ? "Deleting…" : <span>Delete<span className="sr-only"> simulation</span></span>}
          </PendingButton>
        </div>
      </dialog>
    </section>
  );
}
