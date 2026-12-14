/** Show the rolling run allowance and confirm the last available run. */
import { Clock3, Gauge } from "lucide-react";
import { useEffect, useRef } from "react";
import type { RunQuota } from "../types/runs";
import { PendingButton } from "./pending-button";

/** Format a wait duration in seconds for the allowance and error messages. */
export function shortWait(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return minutes > 0 ? `${minutes} min ${remainder} sec` : `${remainder} sec`;
}

/** Render the current allowance, countdown, or retry action. */
export function QuotaCard({ quota, seconds, unavailable, retry, retrying }: {
  quota: RunQuota | null;
  seconds: number | null;
  unavailable: boolean;
  retry: () => void;
  retrying: boolean;
}) {
  const empty = quota?.remaining === 0;
  return (
    <div className={`quota-card${empty ? " quota-waiting" : ""}`} id="run-allowance">
      <div className="quota-heading">
        {empty ? <Clock3 size={18} aria-hidden="true" /> : <Gauge size={18} aria-hidden="true" />}
        <strong>{empty ? "Hourly limit reached" : "Hourly allowance"}</strong>
        {quota && <span className="chip">{quota.remaining} of {quota.limit} left</span>}
      </div>
      {unavailable ? <div className="quota-retry">
        <p role="status">{retrying ? "Checking your allowance…" : "We couldn’t check your allowance."}</p>
        <PendingButton pending={retrying} onClick={retry}>Check again</PendingButton>
      </div> : empty ? <>
        <p role="status">{seconds === 0 ? "Checking for an available run…" : "A run will become available soon."}</p>
        {seconds !== null && seconds > 0 && <p className="quota-countdown">Next run in <strong role="timer">{shortWait(seconds)}</strong></p>}
        <p>You can keep editing your idea or view past reports while you wait.</p>
      </> : <p role="status">{quota ? "Each run restores its slot one hour after it starts." : "Checking available runs…"}</p>}
    </div>
  );
}

/** Show confirmation for the last available run and call the selected action. */
export function LastRunDialog({ open, seconds, onClose, onConfirm }: {
  open: boolean;
  seconds: number | null;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const element = dialog.current;
    if (open && element && !element.open) {
      element.showModal();
      cancel.current?.focus();
    } else if (!open && element?.open) {
      element.close();
    }
  }, [open]);

  return <dialog className="quota-dialog card" ref={dialog} aria-labelledby="last-run-heading"
    aria-describedby="last-run-description" onClose={onClose}>
    <span className="icon-tile"><Clock3 size={20} aria-hidden="true" /></span>
    <h2 id="last-run-heading">Use your last available run?</h2>
    <p id="last-run-description">If you continue, your next run will be available {seconds
      ? `in about ${Math.ceil(seconds / 60)} min` : "after the hourly window updates"}.</p>
    <div className="quota-actions">
      <button className="button secondary" type="button" ref={cancel} onClick={onClose}>Keep editing</button>
      <button className="button primary" type="button" onClick={onConfirm}>Run simulation</button>
    </div>
  </dialog>;
}
