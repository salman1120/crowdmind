/** Coordinate workspace state, submission, account changes, and saved runs. */
import type { Session } from "@supabase/supabase-js";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { localDemo, supabase } from "../components/auth";
import { MAX_CSV_BYTES, readCsv } from "../components/founder-evidence-fields";
import { apiUrl, readError, reportFromRun, requestSignal } from "../lib/api-client";
import { ProtocolFailure, ResponseFailure } from "../lib/failure-details";
import { log } from "../lib/telemetry";
import type { LearnerLevel } from "../types/reports";
import type {
  AcceptedRun, ApiStatus, CurrentRunEvents, DisplayReport, FounderUpload, Idea, RunHistoryResponse, RunProgress,
  RunSummary, SimulationError, Submission, WorkspaceMode,
} from "../types/runs";
import { useRunProgress } from "./use-run-progress";
import { useRunQuota } from "./use-run-quota";

/** Return workspace state, run actions, and refs for keyboard focus. */
export function useWorkspace() {
  const [status, setStatus] = useState<ApiStatus>("checking");
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("product");

  const [result, setResult] = useState<DisplayReport | null>(null);
  const [fromResponseCache, setFromResponseCache] = useState(false);
  const [error, setError] = useState<SimulationError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [liveEvents, setLiveEvents] = useState<CurrentRunEvents | null>(null);
  const [progress, setProgress] = useState<RunProgress | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const loading = submitting || runId !== null;
  const [session, setSession] = useState<Session | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [signOutError, setSignOutError] = useState(false);
  const [authReady, setAuthReady] = useState(!supabase);
  const accessToken = session?.access_token;
  const activeUser = useRef<string | null>(null);
  const submission = useRef<AbortController | null>(null);
  const runHeading = useRef<HTMLHeadingElement>(null);
  const productRunButton = useRef<HTMLButtonElement>(null);
  const canRun = Boolean(session || localDemo);
  const allowance = useRunQuota(apiUrl, canRun, accessToken);
  const [pendingIdea, setPendingIdea] = useState<Submission | null>(null);
  const canSubmit = Boolean(allowance.quota?.remaining) && !allowance.unavailable;
  const [history, setHistory] = useState<RunSummary[] | null>(null);
  const [historyError, setHistoryError] = useState(false);
  const [retryingHistory, setRetryingHistory] = useState(false);
  const [historyRevision, setHistoryRevision] = useState(0);
  const [deleteTarget, setDeleteTarget] = useState<RunSummary | null>(null);
  const [deletingRun, setDeletingRun] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const deleteRequest = useRef<AbortController | null>(null);
  const deleteDialog = useRef<HTMLDialogElement>(null);
  const historyHeading = useRef<HTMLHeadingElement>(null);
  const deletedRun = useRef(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [runTitle, setRunTitle] = useState("");
  const [reportMode, setReportMode] = useState<WorkspaceMode>("product");
  const [viewingSavedRun, setViewingSavedRun] = useState(false);
  const simulationPending = loading && !viewingSavedRun;
  const simulationLabel = submitting ? "Starting simulation…" : simulationPending
    ? "Simulation in progress" : allowance.quota?.remaining === 0 ? "Waiting for next run" : "Run simulation";

  useEffect(() => {
    const dialog = deleteDialog.current;
    if (deleteTarget && !dialog?.open) dialog?.showModal();
    if (!deleteTarget && dialog?.open) dialog.close();
    if (!deleteTarget && deletedRun.current) {
      deletedRun.current = false;
      historyHeading.current?.focus();
    }
  }, [deleteTarget]);

  useEffect(() => {
    if (!canRun) return;
    const controller = new AbortController();
    async function loadHistory() {
      try {
        const response = await fetch(`${apiUrl}/runs?limit=8`, {
          headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
          cache: "no-store",
          signal: requestSignal(12000, controller.signal),
        });
        if (!response.ok) throw new ResponseFailure(response.status);
        const { items }: RunHistoryResponse = await response.json();
        if (!Array.isArray(items)) throw new ProtocolFailure("invalid_payload");
        if (!controller.signal.aborted) {
          setHistory(items);
          setHistoryError(false);
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          log("warn", "web.history", "failed", { code: "HISTORY_UNAVAILABLE", error });
          setHistoryError(true);
        }
      } finally {
        if (!controller.signal.aborted) setRetryingHistory(false);
      }
    }
    void loadHistory();
    return () => controller.abort();
  }, [canRun, accessToken, historyRevision]);

  useEffect(() => {
    if (!supabase) return;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, current) => {
      log("info", "web.auth.session", current ? "signed_in" : "signed_out");
      setSession(current);
      setAuthReady(true);
      const userId = current?.user.id ?? null;
      if (userId !== activeUser.current) {
        activeUser.current = userId;
        submission.current?.abort();
        submission.current = null;
        setSubmitting(false);
        setResult(null);
        setLiveEvents(null);
        setError(null);
        setRunId(null);
        setProgress(null);
        setReconnecting(false);
        setHistory(null);
        setHistoryError(false);
        setRetryingHistory(false);
        deleteRequest.current?.abort();
        deleteRequest.current = null;
        setDeleteTarget(null);
        setDeletingRun(false);
        setDeleteError("");
        setSignOutError(false);
        setViewingSavedRun(false);
        setSelectedId(null);
        setRunTitle("");
        setPendingIdea(null);
      }
    });
    return () => subscription.unsubscribe();
  }, []);

  useRunProgress({
    runId, accessToken, refresh: allowance.refresh, viewingSavedRun, setError, setRunId, setReportMode,
    setProgress, setReconnecting, setHistoryRevision, setResult, setLiveEvents,
  });

  function submitIdea(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading || signingOut || !canRun) return;

    const data = new FormData(event.currentTarget);
    const category = String(data.get("category") ?? "").trim();
    const idea: Idea = {
      name: String(data.get("name") ?? "").trim(),
      description: String(data.get("description") ?? "").trim(),
      price_inr: String(data.get("price_inr") ?? "").trim(),
      target_customer: String(data.get("target_customer") ?? "").trim(),
      ...(category ? { category } : {}),
      ...(data.get("market") === "United States" ? {
        market: "United States", price_usd: String(data.get("price_usd") ?? "").trim(),
      } : {}),

    };

    const file = data.get("founder_csv");
    const upload = file instanceof File && file.name ? file : null;
    const textColumn = String(data.get("founder_text_column") ?? "");
    const dateColumn = String(data.get("founder_date_column") ?? "");
    if (upload && (!textColumn || dateColumn === textColumn || upload.size > MAX_CSV_BYTES)) {
      setError({ message: "Choose a text column and a different date column if needed." });
      return;
    }
    const submission = { idea, upload: upload ? {
      file: upload, text_column: Number(textColumn), date_column: dateColumn ? Number(dateColumn) : null,
    } : undefined };
    void startIdea(submission, !canSubmit || allowance.quota?.remaining === 1);
  }

  function testOffer() {
    if (!selectedId || !result?.can_test_offer || !canSubmit || loading || signingOut) return;
    const offer = { sourceRunId: selectedId, title: runTitle };
    if (allowance.quota?.remaining === 1) setPendingIdea(offer);
    else void startIdea(offer);
  }

  function submitLesson(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading || signingOut || !canRun || !canSubmit) return;
    const data = new FormData(event.currentTarget);
    const article = String(data.get("article") ?? "").trim();
    const level = data.get("level");
    if (!article || (level !== "beginner" && level !== "intermediate" && level !== "advanced")) return;
    const next: Submission = { lesson: { article, level } };
    if (allowance.quota?.remaining === 1) setPendingIdea(next);
    else void startIdea(next);
  }

  async function startIdea(params: Submission, cacheOnly = false) {
    if (submission.current || loading || signingOut || !canRun || (!cacheOnly && !canSubmit)) return;
    const controller = new AbortController();
    submission.current = controller;
    const started = performance.now();
    log("info", "web.simulation.submit", "started");
    setSubmitting(true);
    if (!cacheOnly) {
      setViewingSavedRun(false);
      setSelectedId(null);
      setReportMode("lesson" in params ? "learners" : "product");
      setRunTitle("idea" in params ? params.idea.name : "lesson" in params
        ? `Learners · ${params.lesson.level}` : params.title);
      setProgress(null);
      setReconnecting(false);
      setResult(null);
      setFromResponseCache(false);
      setLiveEvents(null);
    }
    setError(null);

    try {
      let path: string;
      let body: object | undefined;
      if ("sourceRunId" in params) {
        path = `/runs/${encodeURIComponent(params.sourceRunId)}/test-offer`;
      } else if ("lesson" in params) {
        path = "/simulate/learners";
        body = params.lesson;
      } else {
        const { idea, upload } = params;
        path = upload ? "/simulate/with-evidence" : "/simulate";
        body = upload ? { idea, evidence: {
          filename: upload.file.name, content: await readCsv(upload.file),
          text_column: upload.text_column, date_column: upload.date_column,
        } } : idea;
      }
      if (controller.signal.aborted) return;
      const response = await fetch(`${apiUrl}${path}${cacheOnly ? "?cache_only=true" : ""}`, {
        method: "POST",
        headers: {
          ...(body ? { "Content-Type": "application/json" } : {}),
          ...(session ? { Authorization: `Bearer ${session.access_token}` } : {}),
        },
        body: body ? JSON.stringify(body) : undefined,
        signal: requestSignal(15000, controller.signal),
      });
      if (controller.signal.aborted) return;
      if (!response.ok) {
        log("warn", "web.simulation.submit", response.status, {
          started, code: response.status === 429 ? "USER_RATE_LIMIT" : "SUBMISSION_REJECTED",
        });
        const failure = await readError(response);
        if (controller.signal.aborted) return;
        if (cacheOnly && failure.code === "CACHE_MISS" && canSubmit && allowance.quota?.remaining === 1) {
          setPendingIdea(params);
        } else if (response.status === 429 && failure.code === "USER_RATE_LIMIT" && failure.retry_after_seconds) {
          allowance.markExhausted(failure.retry_after_seconds);
        } else setError(failure);
        return;
      }

      const accepted: AcceptedRun = await response.json();
      if (typeof accepted?.runId !== "string") throw new ProtocolFailure("invalid_payload");
      if (controller.signal.aborted) return;
      if (accepted.cachedRun?.result) {
        const run = accepted.cachedRun;
        setViewingSavedRun(true);
        setReportMode(run.simulation_kind ?? "product");
        setRunTitle(run.idea_name);
        setSelectedId(accepted.runId);
        setProgress({ current_step: run.current_step, progress: run.progress, queue: run.queue });
        setResult(reportFromRun(run));
        setFromResponseCache(true);
        setLiveEvents(null);
        runHeading.current?.focus();
        return;
      }
      setProgress({ current_step: null, progress: 0 });
      log("info", "web.simulation.submit", "accepted", { runId: accepted.runId, started });
      setSelectedId(accepted.runId);
      setRunId(accepted.runId);
      allowance.refresh();
      setHistoryRevision((revision) => revision + 1);
      runHeading.current?.focus();
    } catch (error) {
      if (controller.signal.aborted) return;
      log("warn", "web.simulation.submit", "failed", { started, code: "SUBMISSION_UNCONFIRMED", error });
      allowance.refresh();
      setError({ message: cacheOnly ? "Could not check for a saved report. Try again."
        : "Could not confirm submission. Check your run history before trying again." });
    } finally {
      if (submission.current === controller) {
        submission.current = null;
        setSubmitting(false);
      }
    }
  }

  useEffect(() => {
    let active = true;

    async function checkHealth() {
      const started = performance.now();
      let nextStatus: ApiStatus = "down";

      try {
        const response = await fetch(`${apiUrl}/health`, {
          cache: "no-store",
          signal: requestSignal(5000),
        });
        if (!response.ok) throw new ResponseFailure(response.status);
        const data: { status?: unknown } | null = await response.json();
        if (data?.status !== "ok") throw new ProtocolFailure("invalid_payload");
        nextStatus = "ok";
        if (active) log("debug", "web.api.health", "ok", { started });
      } catch (error) {
        if (active) log("warn", "web.api.health", "down", { started, code: "API_UNAVAILABLE", error });
      }

      if (active) setStatus(nextStatus);
    }

    void checkHealth();
    return () => {
      active = false;
    };
  }, []);

  function openRun(run: RunSummary) {
    if (loading) return;
    setSelectedId(run.id);
    setReportMode(run.simulation_kind ?? "product");
    setRunTitle(run.idea_name);
    setResult(null);
    setFromResponseCache(false);
    setLiveEvents(null);
    setError(null);
    setProgress(null);
    setViewingSavedRun(true);
    setRunId(run.id);
    runHeading.current?.focus();
  }

  async function deleteRun() {
    if (!deleteTarget || deleteRequest.current) return;
    const controller = new AbortController();
    const target = deleteTarget.id;
    deleteRequest.current = controller;
    setDeletingRun(true);
    setDeleteError("");
    try {
      const response = await fetch(`${apiUrl}/v1/runs/${target}`, {
        method: "DELETE",
        headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
        signal: requestSignal(15000, controller.signal),
      });
      if (!response.ok && response.status !== 404) {
        log("warn", "web.history.delete", response.status, { runId: target, code: "RUN_DELETE_FAILED" });
        const failure = await readError(response);
        if (!controller.signal.aborted) {
          setDeleteError(failure.code ? failure.message : "Couldn’t delete this run. Try again.");
        }
        return;
      }
      if (controller.signal.aborted) return;
      setHistory((items) => items?.filter((run) => run.id !== target) ?? null);
      setHistoryRevision((revision) => revision + 1);
      if (selectedId === target) {
        setSelectedId(null);
        setRunId(null);
        setRunTitle("");
        setResult(null);
        setLiveEvents(null);
        setError(null);
        setProgress(null);
        setReconnecting(false);
      }
      deletedRun.current = true;
      setDeleteTarget(null);
    } catch (error) {
      if (!controller.signal.aborted) {
        log("warn", "web.history.delete", "failed", { runId: target, code: "RUN_DELETE_FAILED", error });
        setDeleteError("Couldn’t delete this run. Try again.");
      }
    } finally {
      controller.abort();
      if (deleteRequest.current === controller) {
        deleteRequest.current = null;
        setDeletingRun(false);
      }
    }
  }

  async function signOut() {
    if (!supabase || signingOut || submitting) return;
    const userId = activeUser.current;
    setSigningOut(true);
    setSignOutError(false);
    try {
      const { error: authError } = await supabase.auth.signOut();
      if (authError) throw authError;
    } catch (error) {
      log("warn", "web.auth.signout", "failed", { code: "SIGN_OUT_FAILED", error });
      if (activeUser.current === userId) setSignOutError(true);
    } finally {
      setSigningOut(false);
    }
  }

  return {
    accessToken, allowance, authReady, canRun, canSubmit,
    deleteDialog, deleteError, deleteRun, deleteTarget, deletingRun,
    error, fromResponseCache, history, historyError, historyHeading,
    liveEvents, loading, localDemo, openRun, pendingIdea,
    productRunButton, progress, reconnecting, reportMode, result,
    retryingHistory, runHeading, runId, runTitle, selectedId,
    session, setDeleteError, setDeleteTarget, setHistoryRevision, setPendingIdea,
    setRetryingHistory, setWorkspaceMode, signOut, signOutError, signingOut,
    simulationLabel, simulationPending, startIdea, status, submitIdea,
    submitLesson, submitting, testOffer, viewingSavedRun, workspaceMode,
  };
}

export type Workspace = ReturnType<typeof useWorkspace>;
