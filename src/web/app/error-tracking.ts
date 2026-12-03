import { captureEvent, captureException, init, isInitialized, makeFetchTransport, startInactiveSpan, type BrowserOptions, type ErrorEvent } from "@sentry/browser";
import { releaseSha, sentryDsn } from "./sentry-config";

const codes = new Set([
  "UNCAUGHT_ERROR", "UNHANDLED_REJECTION", "AUTH_REQUEST_FAILED", "RUN_FAILED",
  "POLL_UNAVAILABLE", "SUBMISSION_UNCONFIRMED",
]);
const operations = new Set(["web.simulation.submit", "web.simulation.poll"]);
const release = releaseSha(process.env.NEXT_PUBLIC_SENTRY_RELEASE);
const runPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const chunkPattern = /^(?:https?:\/\/[^/]+)?(\/_next\/static\/chunks\/[a-z0-9_.~\/-]+)(?:[?#].*)?$/i;

function safeRun(value: unknown): string | undefined {
  return typeof value === "string" && runPattern.test(value) ? value : undefined;
}

export function scrubError(event: ErrorEvent): ErrorEvent | null {
  const code = event.tags?.error_code;
  if (typeof code !== "string" || !codes.has(code)) return null;
  const sha = releaseSha(event.release);
  const runId = safeRun(event.tags?.run_id);
  const scripts = new Set(Array.from(document.scripts, (script) => script.src));
  const frames = (event.exception?.values ?? []).flatMap(({ stacktrace }) =>
    (stacktrace?.frames ?? []).flatMap(({ filename, lineno, colno }) => {
      const chunk = filename && scripts.has(filename) ? filename.match(chunkPattern)?.[1] : undefined;
      return chunk && typeof lineno === "number"
        ? [{ filename: chunk, lineno, colno: typeof colno === "number" ? colno : undefined }]
        : [];
    }));
  return {
    type: undefined, event_id: event.event_id, timestamp: event.timestamp, platform: "javascript", level: "error",
    message: code, fingerprint: [code], release: sha,
    tags: { error_code: code, ...(runId && { run_id: runId }), ...(sha && { release: sha }) },
    ...(frames.length && { exception: { values: [{ type: code, stacktrace: { frames } }] } }),
  };
}

export const scrubSpan: NonNullable<BrowserOptions["beforeSendSpan"]> = (span) => {
  const runId = safeRun(span.attributes.run_id);
  const sha = releaseSha(span.attributes["sentry.release"]);
  const status = span.attributes["http.response.status_code"];
  return {
    name: operations.has(span.name) ? span.name : "web.operation",
    trace_id: span.trace_id, span_id: span.span_id, start_timestamp: span.start_timestamp,
    end_timestamp: span.end_timestamp, status: span.status === "error" ? "error" : "ok", is_segment: true,
    attributes: {
      "sentry.platform": "javascript",
      ...(runId && { run_id: runId }),
      ...(sha && { "sentry.release": sha }),
      ...(typeof status === "number" && Number.isInteger(status) && status >= 100 && status <= 599
        && { "http.response.status_code": status }),
    },
  };
};

export function initErrorTracking(): boolean {
  const dsn = sentryDsn(process.env.NEXT_PUBLIC_SENTRY_DSN);
  if (!dsn || isInitialized()) return false;
  try {
    return !!init({
      dsn: dsn.href, release, defaultIntegrations: false, sendClientReports: false, maxBreadcrumbs: 0,
      tracePropagationTargets: [], tracesSampleRate: 0.01, beforeSend: scrubError, beforeSendSpan: scrubSpan,
      transport: (options) => makeFetchTransport({ ...options, fetchOptions: { referrerPolicy: "no-referrer" } }),
      dataCollection: {
        userInfo: false, cookies: false, httpHeaders: false, httpBodies: [],
        urlQueryParams: false, stackFrameVariables: false, frameContextLines: 0,
      },
    });
  } catch {
    return false;
  }
}

export function reportWebFailure(code: string, runId?: string, error?: unknown) {
  if (!isInitialized() || !codes.has(code)) return;
  const tags = { error_code: code, run_id: safeRun(runId) };
  if (error instanceof Error) captureException(error, { tags });
  else captureEvent({ message: code, tags });
}

export function reportWebTiming(step: string, status: string | number, started: number, runId?: string) {
  if (!isInitialized() || !operations.has(step)) return;
  const endTime = Date.now() / 1000;
  const span = startInactiveSpan({
    name: step, forceTransaction: true, parentSpan: null,
    startTime: endTime - Math.max(0, performance.now() - started) / 1000,
    attributes: {
      run_id: safeRun(runId), "sentry.release": release,
      "http.response.status_code": typeof status === "number" ? status : undefined,
    },
  });
  if (status === "failed" || (typeof status === "number" && status >= 500)) span.setStatus({ code: 2 });
  span.end(endTime);
}
