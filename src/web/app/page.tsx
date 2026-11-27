"use client";

import type { Session } from "@supabase/supabase-js";
import { type FormEvent, useEffect, useState } from "react";
import { EmailLogin, localDemo, supabase } from "./auth";
import { log } from "./telemetry";

type Simulation = {
  buyPercent: number;
  customers: {
    name: string;
    decision: "BUY" | "NO";
    reason: string;
    citation?: { quote: string; video_url: string; is_fixture: boolean } | null;
  }[];
  evidence?: {
    search_phrase: string;
    city: string | null;
    city_search_used: boolean;
    video_count: number;
    comment_count: number;
    city_mentions: number;
  } | null;
};

function evidenceLabel(evidence: NonNullable<Simulation["evidence"]>): string {
  const base = `Evidence: ${evidence.comment_count} YouTube comments from ${evidence.video_count} videos (search: "${evidence.search_phrase}")`;
  if (!evidence.city) return `${base}. Comments are from across India, not one city.`;
  const scope = evidence.city_search_used
    ? `Videos were searched for ${evidence.city}`
    : `Not enough ${evidence.city}-specific videos, so India-wide comments were used`;
  return `${base}. ${scope}; ${evidence.city_mentions} of ${evidence.comment_count} comments mention ${evidence.city}.`;
}

type SimulationError = {
  message: string;
  fields?: Record<string, string>;
  retry_after_seconds?: number | null;
};

type Run = {
  status: "queued" | "running" | "succeeded" | "failed";
  current_step: string | null;
  progress: number;
  result: Simulation | null;
  failure_message: string | null;
};

const steps = [
  { id: "research", label: "Research comments", completeAt: 33 },
  { id: "personas", label: "Create personas", completeAt: 66 },
  { id: "initial_votes", label: "Collect reactions", completeAt: 100 },
];

async function readError(response: Response): Promise<SimulationError> {
  const body: { error?: SimulationError } | null = await response.json().catch(() => null);
  return body?.error ?? { message: "Simulation failed. Try again." };
}

const fieldLabels: Record<string, string> = {
  name: "Idea name",
  description: "Description",
  price_inr: "Price",
  target_customer: "Audience",
};

type ApiStatus = "checking" | "ok" | "down";

const apiUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000")
  .replace(/\/+$/, "");

export default function Home() {
  const [status, setStatus] = useState<ApiStatus>("checking");

  const [result, setResult] = useState<Simulation | null>(null);
  const [error, setError] = useState<SimulationError | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);
  const [progress, setProgress] = useState<Pick<Run, "current_step" | "progress"> | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const loading = submitting || runId !== null;
  const [session, setSession] = useState<Session | null>(null);
  const [authReady, setAuthReady] = useState(!supabase);
  const accessToken = session?.access_token;

  useEffect(() => {
    const onError = () => log("error", "web.runtime", "failed", { code: "UNCAUGHT_ERROR" });
    const onRejection = () => log("error", "web.runtime", "failed", { code: "UNHANDLED_REJECTION" });
    window.addEventListener("error", onError);
    window.addEventListener("unhandledrejection", onRejection);
    return () => {
      window.removeEventListener("error", onError);
      window.removeEventListener("unhandledrejection", onRejection);
    };
  }, []);

  useEffect(() => {
    if (!supabase) return;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((_event, current) => {
      log("info", "web.auth.session", current ? "signed_in" : "signed_out");
      setSession(current);
      setAuthReady(true);
      if (!current) {
        setResult(null);
        setError(null);
        setRunId(null);
        setProgress(null);
        setReconnecting(false);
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
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12000)]),
        });
        if (controller.signal.aborted) return;
        log(response.ok ? "debug" : "warn", "web.simulation.poll", response.status, {
          runId: runId ?? undefined, started, code: response.ok ? undefined : "POLL_REJECTED",
        });
        if (response.status >= 500) throw new Error("Temporary server failure");
        if (!response.ok) {
          const failure = await readError(response);
          if (controller.signal.aborted) return;
          setError(failure);
          setRunId(null);
          return;
        }

        const run: Run = await response.json();
        if (controller.signal.aborted) return;
        if (run.current_step && run.current_step !== previousStep) {
          previousStep = run.current_step;
          const knownStep = steps.find((step) => step.id === run.current_step);
          if (knownStep) log("info", `web.simulation.${knownStep.id}`, "observed", {
            runId: runId ?? undefined,
          });
        }
        setProgress({ current_step: run.current_step, progress: run.progress });
        setReconnecting(false);
        retryDelay = 2000;
        if (run.status === "succeeded" || run.status === "failed") {
          log(run.status === "failed" ? "warn" : "info", "web.simulation", run.status, {
            runId: runId ?? undefined, code: run.status === "failed" ? "RUN_FAILED" : undefined,
          });
          if (run.result) setResult(run.result);
          else setError({ message: run.failure_message ?? (run.status === "succeeded"
            ? "The source evidence for this run has expired." : "Simulation failed. Try again.") });
          setRunId(null);
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
        log("warn", "web.simulation.poll", "retrying", { runId: runId ?? undefined, started, code: "POLL_UNAVAILABLE" });
        setReconnecting(true);
        retryDelay = Math.min(retryDelay * 2, 10000);
      }
      timer = setTimeout(() => { void poll(); }, retryDelay);
    }

    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [runId, accessToken]);

  async function submitIdea(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading || (!session && !localDemo)) return;

    const data = new FormData(event.currentTarget);
    const idea = {
      name: String(data.get("name") ?? "").trim(),
      description: String(data.get("description") ?? "").trim(),
      price_inr: String(data.get("price_inr") ?? "").trim(),
      target_customer: String(data.get("target_customer") ?? "").trim(),
    };

    const started = performance.now();
    log("info", "web.simulation.submit", "started");
    setSubmitting(true);
    setProgress(null);
    setReconnecting(false);
    setResult(null);
    setError(null);

    try {
      const response = await fetch(`${apiUrl}/simulate`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(session ? { Authorization: `Bearer ${session.access_token}` } : {}),
        },
        body: JSON.stringify(idea),
        signal: AbortSignal.timeout(15000),
      });
      if (!response.ok) {
        log("warn", "web.simulation.submit", response.status, {
          started, code: response.status === 429 ? "USER_RATE_LIMIT" : "SUBMISSION_REJECTED",
        });
        setError(await readError(response));
        return;
      }

      const accepted: { runId: string } = await response.json();
      setProgress({ current_step: null, progress: 0 });
      log("info", "web.simulation.submit", "accepted", { runId: accepted.runId, started });
      setRunId(accepted.runId);
    } catch {
      log("warn", "web.simulation.submit", "failed", { started, code: "SUBMISSION_UNCONFIRMED" });
      setError({ message: "Could not confirm submission. Check your run history before trying again." });
    } finally {
      setSubmitting(false);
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
          signal: AbortSignal.timeout(5000),
        });
        if (response.ok) {
          const data: { status?: unknown } | null = await response.json();
          if (data?.status === "ok") nextStatus = "ok";
        }
      } catch {
        // Network, timeout, and invalid responses all indicate a down API.
      }

      if (active) {
        log(nextStatus === "ok" ? "debug" : "warn", "web.api.health", nextStatus, {
          started, code: nextStatus === "down" ? "API_UNAVAILABLE" : undefined,
        });
        setStatus(nextStatus);
      }
    }

    void checkHealth();
    return () => {
      active = false;
    };
  }, []);

  return (
    <main>
      <h1>Crowd Mind</h1>
      <p className="api-status" role="status">API {status}</p>
      {!authReady && <p role="status">Checking sign-in…</p>}
      {authReady && !session && supabase && <EmailLogin client={supabase} />}
      {authReady && !supabase && !localDemo && <p role="alert">Email sign-in is unavailable.</p>}
      {session && (
        <button type="button" disabled={submitting} onClick={() => { void supabase?.auth.signOut(); }}>
          Sign out
        </button>
      )}
      {(session || localDemo) && <form onSubmit={submitIdea} className="panel" aria-busy={loading}>
        <fieldset disabled={loading}>
          <legend>Test an idea</legend>
          <label>
            Idea name
            <input name="name" defaultValue="Lunchbox Club" required maxLength={500} />
          </label>
          <label>
            Description
            <textarea
              name="description"
              defaultValue="A weekday lunch subscription for office teams"
              required
              maxLength={500}
              rows={3}
            />
          </label>
          <label>
            Price (INR)
            <input name="price_inr" inputMode="decimal" defaultValue="1799.00" required />
          </label>
          <label>
            Audience
            <input name="target_customer" defaultValue="Office workers in Pune" required maxLength={500} />
          </label>
          <button type="submit">{loading ? "Simulating…" : "Simulate"}</button>
        </fieldset>
      </form>}

      <div role="status">
        {submitting && <p>Submitting your idea…</p>}
        {runId && <p>{reconnecting ? "Reconnecting to your run…" : "Simulating your idea…"}</p>}
      </div>
      {progress && (
        <section className="panel results" aria-label="Simulation progress">
          {steps.map((step) => (
            <label key={step.id}>
              {step.label}
              <progress
                max={100}
                value={progress.progress >= step.completeAt ? 100
                  : runId && progress.current_step === step.id ? undefined : 0}
                style={{ width: "100%" }}
              />
            </label>
          ))}
        </section>
      )}
      {error && (
        <div className="error" role="alert">
          <p>{error.message}</p>
          {error.retry_after_seconds && (
            <p>Try again in {Math.ceil(error.retry_after_seconds / 60)} min.</p>
          )}
          {error.fields && Object.keys(error.fields).length > 0 && (
            <ul>
              {Object.entries(error.fields).map(([field, message]) => (
                <li key={field}>{fieldLabels[field] ?? field}: {message}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      {result && (
        <section className="panel results" aria-label="Simulation results">
          <h2 aria-live="polite">{result.buyPercent}% would buy</h2>
          <p>This is a simulated panel. Real customers may respond differently.</p>
          {result.evidence && <p className="evidence-scope">{evidenceLabel(result.evidence)}</p>}
          <table aria-label="Simulated customer decisions">
            <thead>
              <tr><th scope="col">Customer</th><th scope="col">Decision</th><th scope="col">Reason and source</th></tr>
            </thead>
            <tbody>
              {result.customers.map(({ name, decision, reason, citation }) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  <td className={decision === "BUY" ? "buy" : undefined}>{decision}</td>
                  <td>
                    {reason}
                    {citation && (
                      <div>
                        <q>{citation.quote}</q>
                        {citation.is_fixture ? <small> · Demo fixture</small> : (
                          <> · <a href={citation.video_url} target="_blank" rel="noreferrer">Source video</a></>
                        )}
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </main>
  );
}
