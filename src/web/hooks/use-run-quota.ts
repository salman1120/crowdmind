/** Load the run quota, count down to the next slot, and retry a failed read. */
import { useCallback, useEffect, useRef, useState } from "react";
import { log } from "../lib/telemetry";
import { ResponseFailure } from "../lib/failure-details";

import type { QuotaResponse, RunQuota } from "../types/runs";

/** Track the account allowance and return countdown, refresh, and retry controls. */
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
