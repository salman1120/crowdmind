/** Follow progress events and poll for the authoritative terminal report. */
import { type Dispatch, type SetStateAction, useEffect } from "react";
import { steps } from "../components/stepper";
import { apiUrl, readError, reportFromRun, requestSignal } from "../lib/api-client";
import { ResponseFailure } from "../lib/failure-details";
import { readRunStream } from "../lib/run-stream";
import { log } from "../lib/telemetry";
import type { CurrentRunEvents, DisplayReport, Run, RunProgress, SimulationError, WorkspaceMode } from "../types/runs";

type Setter<T> = Dispatch<SetStateAction<T>>;

interface RunProgressOptions {
  runId: string | null;
  accessToken?: string;
  refresh: () => void;
  viewingSavedRun: boolean;
  setError: Setter<SimulationError | null>;
  setRunId: Setter<string | null>;
  setReportMode: Setter<WorkspaceMode>;
  setProgress: Setter<RunProgress | null>;
  setReconnecting: Setter<boolean>;
  setHistoryRevision: Setter<number>;
  setResult: Setter<DisplayReport | null>;
  setLiveEvents: Setter<CurrentRunEvents | null>;
}

/** Track an active run through events, with polling recovery and a final report read. */
export function useRunProgress({
  runId, accessToken, refresh, viewingSavedRun, setError, setRunId, setReportMode, setProgress,
  setReconnecting, setHistoryRevision, setResult, setLiveEvents,
}: RunProgressOptions) {
  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let retryDelay = 2000;
    let previousStep: string | null = null;

    async function poll() {
      const started = performance.now();
      try {
        const response = await fetch(`${apiUrl}/runs/${runId}`, {
          headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
          cache: "no-store",
          signal: requestSignal(12000, controller.signal),
        });
        if (controller.signal.aborted) return;
        log(response.ok ? "debug" : "warn", "web.simulation.poll", response.status, {
          runId: runId ?? undefined, started, code: response.ok ? undefined : "POLL_REJECTED",
        });
        if (response.status >= 500) throw new ResponseFailure(response.status);
        if (!response.ok) {
          const failure = await readError(response);
          if (controller.signal.aborted) return;
          setError(failure);
          setRunId(null);
          return;
        }

        const run: Run = await response.json();
        if (controller.signal.aborted) return;
        setReportMode(run.simulation_kind ?? "product");
        if (run.current_step && run.current_step !== previousStep) {
          previousStep = run.current_step;
          const knownStep = steps.find((step) => step.id === run.current_step);
          if (knownStep) log("info", `web.simulation.${knownStep.id}`, "observed", {
            runId: runId ?? undefined,
          });
        }
        setProgress({ current_step: run.current_step, progress: run.progress, queue: run.queue });
        setReconnecting(false);
        retryDelay = 2000;
        if (run.status === "succeeded" || run.status === "failed") {
          setHistoryRevision((revision) => revision + 1);
          log(run.status === "failed" ? "warn" : "info", "web.simulation", run.status, {
            runId: runId ?? undefined, code: run.status === "failed" ? "RUN_FAILED" : undefined,
          });
          if (run.result) setResult(reportFromRun(run));
          else setError({
            message: run.failure_message ?? (run.status === "succeeded"
              ? "This report is unavailable." : "Simulation failed. Try again."),
            retry_after_seconds: run.retry_after_seconds,
          });
          if (run.status === "failed" && (run.failure_code === "MODEL_BUSY" || run.failure_code === "PROVIDER_UNAVAILABLE")) {
            refresh();
          }
          setRunId(null);
          return;
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        log("warn", "web.simulation.poll", "retrying", { runId: runId ?? undefined, started, code: "POLL_UNAVAILABLE", error });
        setReconnecting(true);
        retryDelay = Math.min(retryDelay * 2, 10000);
      }
      timer = setTimeout(() => { void poll(); }, retryDelay);
    }

    const currentRun = runId;
    async function updateRun() {
      if (!viewingSavedRun) {
        try {
          await readRunStream(`${apiUrl}/runs/${currentRun}/events`, accessToken, controller.signal, (event) => {
            if (controller.signal.aborted) return;
            if (event.kind === "queue") {
              setProgress((current) => current?.current_step
                ? current : { current_step: null, progress: 0, queue: event.queue });
            } else if (event.kind === "progress") {
              setProgress({ current_step: event.step, progress: event.progress });
            } else {
              setLiveEvents((previous) => ({
                run: currentRun,
                items: previous?.run === currentRun
                  ? [...previous.items.filter((item) => item.seq !== event.seq), event] : [event],
              }));
            }
          });
        } catch (error) {
          if (!controller.signal.aborted) {
            log("warn", "web.simulation.stream", "polling_fallback", { runId: currentRun, code: "RUN_STREAM_INTERRUPTED", error });
          }
        }
      }
      if (!controller.signal.aborted) await poll();
    }
    void updateRun();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [runId, accessToken, refresh, viewingSavedRun]);
}
