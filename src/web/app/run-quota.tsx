import { log } from "./telemetry";
import { ResponseFailure } from "./failure-details";
import { Clock3, Gauge } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { PendingButton } from "./pending-button";

type RunQuota = { limit: number; remaining: number; nextAt: number | null };
type QuotaResponse = { limit: number; remaining: number; next_slot_in_seconds: number | null };

export function useRunQuota(apiUrl: string, enabled: boolean, token?: string) {
  const [quota, setQuota] = useState<RunQuota | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [revision, setRevision] = useState(0);
  const [now, setNow] = useState(0);
  const activeRequest = useRef<AbortController | null>(null);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    setQuota(null);
    setUnavailable(false);
    setRetrying(false);
  }, [enabled, token]);

  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    const timeout = setTimeout(() => controller.abort(new DOMException("Request timed out", "TimeoutError")), 12000);
    let cancelled = false;
    async function load() {
      try {
        const response = await fetch(`${apiUrl}/runs/quota`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok) throw new ResponseFailure(response.status);
        const data: QuotaResponse = await response.json();
        if (cancelled || controller.signal.aborted) return;
        const checkedAt = Date.now();
        setNow(checkedAt);
        setQuota({
          limit: data.limit, remaining: data.remaining,
          nextAt: data.next_slot_in_seconds === null ? null : checkedAt + data.next_slot_in_seconds * 1000,
        });
        setUnavailable(false);
      } catch (error) {
        if (!cancelled && activeRequest.current === controller) log("warn", "web.quota", "failed", { code: "QUOTA_UNAVAILABLE", error });
        if (!cancelled && activeRequest.current === controller) setUnavailable(true);
      } finally {
        clearTimeout(timeout);
        if (!cancelled && activeRequest.current === controller) setRetrying(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timeout);
    };
  }, [apiUrl, enabled, token, revision]);

  useEffect(() => {
    if (!enabled) return;
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [enabled, refresh]);

  const nextAt = quota?.nextAt;
  useEffect(() => {
    if (!enabled || nextAt == null) return;
    const interval = setInterval(() => setNow(Date.now()), 1000);
    const reset = setTimeout(refresh, Math.max(0, nextAt - Date.now()));
    return () => {
      clearInterval(interval);
      clearTimeout(reset);
    };
  }, [enabled, nextAt, refresh]);

  function markExhausted(seconds: number) {
    const checkedAt = Date.now();
    const controller = activeRequest.current;
    activeRequest.current = null;
    controller?.abort();
    setNow(checkedAt);
    setQuota((current) => ({ limit: current?.limit ?? 3, remaining: 0, nextAt: checkedAt + seconds * 1000 }));
    setUnavailable(false);
    setRetrying(false);
  }

  function retry() {
    if (retrying) return;
    setRetrying(true);
    refresh();
  }

  const seconds = nextAt == null ? null : Math.max(0, Math.ceil((nextAt - now) / 1000));
  return { quota, unavailable, refresh, retry, retrying, markExhausted, seconds };
}

export function shortWait(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return minutes > 0 ? `${minutes} min ${remainder} sec` : `${remainder} sec`;
}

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
