"use client";

import { Activity, ArrowRight, ChevronDown, CircleAlert, ClipboardList, Clock3, FlaskConical, History, LogOut, PanelsTopLeft, Play, Sparkles, Trash2 } from "lucide-react";
import { Report, Stepper, type AIUsage, type LearnerLevel, type LearnerSimulation, type OfferComparison, type Simulation, steps } from "./run-view";
import { readRunStream, type LiveEvent, type QueuePosition } from "./run-stream";
import { LastRunDialog, QuotaCard, shortWait, useRunQuota } from "./run-quota";
import type { Session } from "@supabase/supabase-js";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { EmailLogin, localDemo, supabase } from "./auth";
import { ReportShare } from "./report-share";
import { ReportExports } from "./report-exports";
import { PendingButton } from "./pending-button";
import { log } from "./telemetry";
import { ResponseFailure, ProtocolFailure } from "./failure-details";

import { FounderEvidenceFields, MAX_CSV_BYTES, readCsv } from "./founder-evidence-fields";

type Idea = { name: string; description: string; price_inr: string; target_customer: string; category?: string };
type FounderUpload = { file: File; text_column: number; date_column: number | null };
type LearnerLesson = { article: string; level: LearnerLevel };
type Submission = { idea: Idea; upload?: FounderUpload } | { sourceRunId: string; title: string }
  | { lesson: LearnerLesson };
type WorkspaceMode = "product" | "learners";

type SimulationError = {
  code?: string;
  message: string;
  fields?: Record<string, string>;
  retry_after_seconds?: number | null;
};

type Run = {
  status: "queued" | "running" | "succeeded" | "failed";
  current_step: string | null;
  queue?: QueuePosition | null;
  progress: number;
  result: Simulation | LearnerSimulation | null;
  simulation_kind?: WorkspaceMode;
  ai_usage?: AIUsage | null;
  offer_comparison?: OfferComparison | null;
  can_test_offer?: boolean;
  share_available?: boolean;
  failure_message: string | null;
  failure_code?: string | null;
  retry_after_seconds?: number | null;
};

type RunSummary = {
  id: string;
  idea_name: string;
  status: Run["status"];
  simulation_kind?: WorkspaceMode;
  created_at: string;
};

function reportFromRun(run: Run) {
  return run.result ? {
    ...run.result, ai_usage: run.ai_usage, offer_comparison: run.offer_comparison,
    can_test_offer: run.can_test_offer, share_available: run.share_available,
  } : null;
}

const historyDate = new Intl.DateTimeFormat("en-IN", {
  day: "numeric", month: "short", timeZone: "Asia/Kolkata",
});

async function readError(response: Response): Promise<SimulationError> {
  const body: { error?: SimulationError } | null = await response.json().catch((error: unknown) => {
    log("warn", "web.api.response", response.status, { code: "API_ERROR_RESPONSE_INVALID", error });
    return null;
  });
  return body?.error ?? { message: "Simulation failed. Try again." };
}

const fieldLabels: Record<string, string> = {
  name: "Idea name",
  description: "Description",
  price_inr: "Price",
  target_customer: "Audience",
  category: "Category",
  article: "Tutorial or article",
  level: "Topic level",
};

type ApiStatus = "checking" | "ok" | "down";
const serviceStatus = { checking: "Checking status", ok: "Operational", down: "Unavailable" };

function requestSignal(timeout: number, parent?: AbortSignal): AbortSignal {
  const controller = new AbortController();
  if (parent?.aborted) {
    controller.abort();
    return controller.signal;
  }
  const abort = () => controller.abort();
  const timer = setTimeout(() => controller.abort(new DOMException("Request timed out", "TimeoutError")), timeout);
  parent?.addEventListener("abort", abort, { once: true });
  controller.signal.addEventListener("abort", () => {
    clearTimeout(timer);
    parent?.removeEventListener("abort", abort);
  }, { once: true });
  return controller.signal;
}

const apiUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000")
  .replace(/\/+$/, "");

export default function Home() {
  const [status, setStatus] = useState<ApiStatus>("checking");
  const [workspaceMode, setWorkspaceMode] = useState<WorkspaceMode>("product");

  const [result, setResult] = useState<((Simulation | LearnerSimulation) & Pick<Run, "ai_usage" | "offer_comparison" | "can_test_offer" | "share_available">) | null>(null);
  const [fromResponseCache, setFromResponseCache] = useState(false);
  const [error, setError] = useState<SimulationError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [liveEvents, setLiveEvents] = useState<{ run: string; items: LiveEvent[] } | null>(null);
  const [progress, setProgress] = useState<Pick<Run, "current_step" | "progress" | "queue"> | null>(null);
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
        const { items }: { items: RunSummary[] } = await response.json();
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
            allowance.refresh();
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
  }, [runId, accessToken, allowance.refresh, viewingSavedRun]);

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

      const accepted: { runId: string; cachedRun?: Run & { idea_name: string } } = await response.json();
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

  return (
    <>
      <a className="skip-link" href="#workspace">Skip to workspace</a>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand"><span className="brand-mark"><Activity size={22} /></span>Crowd Mind</div>
          <div className={session ? "account signed-in" : "account"}>
            {localDemo && <span className="mode-tag"><FlaskConical size={14} /> Demo mode</span>}
            {session && (
              <>
                <span className="email" title={session.user.email}>{session.user.email}</span>
                <PendingButton className="button secondary sign-out" disabled={submitting}
                  pending={signingOut} onClick={() => { void signOut(); }}>
                  <LogOut size={15} aria-hidden="true" />
                  <span className="sign-out-label">
                    <span aria-hidden={signingOut}>Sign out</span>
                    <span aria-hidden={!signingOut}>Signing out…</span>
                  </span>
                </PendingButton>
              </>
            )}
            <span className={`service-status ${status}`} tabIndex={0}>
              <span className="status-dot" aria-hidden="true" />
              <span className="sr-only" role="status">Service status, {serviceStatus[status]}</span>
              <span className="status-tooltip" aria-hidden="true">{serviceStatus[status]}</span>
            </span>
          </div>
        </div>
        <div className={signOutError ? "account-feedback has-error" : "account-feedback"} role="status">
          {signingOut ? <span className="sr-only">Signing out…</span> : signOutError ? "Couldn’t sign out. Try again." : null}
        </div>
      </header>
      <main id="workspace" tabIndex={-1}>
        <div className="page-heading">
          <div>
            <div className="breadcrumbs"><PanelsTopLeft size={15} /> Workspace <span>/</span> Simulations</div>
            <h1>{workspaceMode === "product" ? "Market simulation" : "Learner simulation"}</h1>
            <p>{workspaceMode === "product" ? "Test an idea and price with a simulated customer panel."
              : "Find what readers understand and where your explanation loses them."}</p>
          </div>
        </div>
        <div className="workspace-grid">
          <aside className="sidebar" aria-label="Run controls">
            {!authReady && <p className="card" role="status">Checking sign-in…</p>}
            {authReady && !session && supabase && <EmailLogin client={supabase} />}
            {authReady && !supabase && !localDemo && <p className="card" role="alert">Email sign-in is unavailable right now.</p>}
            {canRun && <>
              <section className="card form-card" aria-labelledby="new-run-heading">
                <div className="section-heading"><span className="icon-tile"><FlaskConical size={19} /></span>
                  <div><h2 id="new-run-heading">New simulation</h2>
                    <p>{workspaceMode === "product" ? "Define the offer your panel will evaluate."
                      : "Choose a topic level and paste your tutorial or article."}</p></div>
                </div>
                <div className="workspace-modes" role="group" aria-label="Simulation mode">
                  <button type="button" className="button"
                    aria-pressed={workspaceMode === "product"} onClick={() => setWorkspaceMode("product")}>Product</button>
                  <button type="button" className="button"
                    aria-pressed={workspaceMode === "learners"} onClick={() => setWorkspaceMode("learners")}>Learners</button>
                </div>
                <QuotaCard {...allowance} />
                <form hidden={workspaceMode !== "product"} key={`product-${session?.user.id ?? "demo"}`} onSubmit={submitIdea} aria-busy={submitting}>
                  <fieldset disabled={loading}>
                    <label>Idea name<input name="name" placeholder="Lunchbox Club" required maxLength={500} /></label>
                    <label>Description<textarea name="description" placeholder="A weekday lunch subscription for office teams"
                      required maxLength={500} rows={3} /></label>
                    <label>Target customer<input name="target_customer" placeholder="Office workers in Pune" required maxLength={500} /></label>
                    <label>Price (INR)<span className="price-field"><span aria-hidden="true">₹</span>
                      <input name="price_inr" inputMode="decimal" placeholder="1799.00" required /></span></label>
                    <label><span>Category <span className="muted">(optional)</span></span>
                      <input name="category" placeholder="Auto-detect from your idea" maxLength={500} /></label>
                    {session && <FounderEvidenceFields />}
                    <button ref={productRunButton} className="button primary run-button" type="submit" disabled={!canSubmit || signingOut}
                      data-pending={simulationPending} aria-describedby="run-allowance">
                      <Play size={16} />{simulationLabel}<ArrowRight size={17} />
                    </button>
                    {!canSubmit && (allowance.quota || allowance.unavailable) &&
                      <button type="submit" className="button secondary" disabled={signingOut}>
                        Check for saved report
                      </button>}
                  </fieldset>
                </form>
                <form className="learner-form" hidden={workspaceMode !== "learners"} key={`learners-${session?.user.id ?? "demo"}`}
                  onSubmit={submitLesson} aria-busy={submitting}>
                  <fieldset disabled={loading}>
                    <label><span>Tutorial or article <span className="muted">(up to 3,000 characters)</span></span>
                      <textarea name="article" rows={7} maxLength={3000} required /></label>
                    <label>Topic level
                      <span className="learner-level-field">
                        <select name="level" defaultValue="beginner">
                          <option value="beginner">Beginner</option>
                          <option value="intermediate">Intermediate</option>
                          <option value="advanced">Advanced</option>
                        </select>
                        <ChevronDown size={17} aria-hidden="true" />
                      </span>
                    </label>
                    <button className="button primary run-button" type="submit" disabled={!canSubmit || signingOut}
                      data-pending={simulationPending} aria-describedby="run-allowance">
                      <Play size={16} />{simulationPending ? simulationLabel : "Run learner panel"}<ArrowRight size={17} />
                    </button>
                  </fieldset>
                </form>
                <LastRunDialog open={pendingIdea !== null && canSubmit && allowance.quota?.remaining === 1}
                  seconds={allowance.seconds} onClose={() => {
                    const restore = pendingIdea && "idea" in pendingIdea;
                    setPendingIdea(null);
                    if (restore) requestAnimationFrame(() => productRunButton.current?.focus());
                  }}
                  onConfirm={() => {
                    if (pendingIdea) void startIdea(pendingIdea);
                    setPendingIdea(null);
                  }} />
              </section>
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
                      <span><strong>{run.idea_name}</strong><small>{historyDate.format(new Date(run.created_at))}</small></span>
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
            </>}
          </aside>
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
                  ? "Submitting your idea…" : progress?.queue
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
            {!loading && !error && !result && <div className="card empty-state">
              <div className="empty-icon"><Sparkles size={28} /></div>
              <h3>{canRun ? "Ready when you are" : "Your research workspace"}</h3>
              <p>{canRun && workspaceMode === "learners" ? "Run a learner panel to see confusing sentences and a suggested rewrite."
                : canRun ? "Run a simulation to see purchase intent, customer objections, and an offer you can test."
                : "Sign in to run a simulation and review your customer panel’s findings here."}</p>
            </div>}
            {result && selectedId && canRun && !signingOut &&
              <ReportExports key={`exports-${selectedId}`} api={apiUrl} runId={selectedId} accessToken={accessToken} />}
            {result && <Report result={result} usage={result.ai_usage} comparison={result.offer_comparison}
              fromResponseCache={fromResponseCache}
              onTestOffer={result.can_test_offer && canSubmit && selectedId && !loading && !signingOut ? testOffer : undefined} />}
            {result?.share_available && selectedId && <ReportShare key={selectedId} api={apiUrl}
              runId={selectedId} accessToken={accessToken} />}
          </section>
        </div>
      </main>
    </>
  );
}
