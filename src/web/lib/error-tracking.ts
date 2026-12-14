/** Initialize Sentry and scrub outbound browser diagnostics. */
import { captureEvent, captureException, init, isInitialized, makeFetchTransport, startInactiveSpan, type BrowserOptions, type ErrorEvent } from "@sentry/browser";
import { releaseSha, sentryDsn } from "./sentry-config";

const codes = new Set([
  "UNCAUGHT_ERROR", "UNHANDLED_REJECTION", "AUTH_REQUEST_FAILED", "RUN_FAILED",
  "POLL_UNAVAILABLE", "SUBMISSION_UNCONFIRMED", "HISTORY_UNAVAILABLE", "RUN_DELETE_FAILED",
  "SIGN_OUT_FAILED", "RUN_STREAM_INTERRUPTED", "REPORT_EXPORT_FAILED", "SHARE_UPDATE_FAILED",
  "SHARE_READ_FAILED", "STATUS_UNAVAILABLE", "QUOTA_UNAVAILABLE", "EVIDENCE_FILE_READ_FAILED",
  "API_UNAVAILABLE", "SUBMISSION_REJECTED", "WEB_RENDER_FAILED",
]);
const diagnosticSteps = new Set([
  "web.runtime", "web.render", "web.render.root", "web.api.health", "web.auth.send_otp", "web.auth.verify_otp", "web.auth.signout",
  "web.history", "web.history.delete", "web.simulation", "web.simulation.poll", "web.simulation.submit",
  "web.simulation.stream", "web.report.export.pdf", "web.report.export.csv", "web.share.create", "web.share.revoke",
  "web.share.read", "web.status", "web.quota", "web.evidence.file",
]);
const reasons = new Set([
  "http", "timeout", "content_type", "unexpected_eof", "frame_too_large",
  "invalid_json", "invalid_payload", "type_error", "aborted", "dom_error", "exception", "non_error_rejection",
]);
const errorTypes = new Set(["Error", "TypeError", "SyntaxError", "DOMException"]);
const operations = new Set(["web.simulation.submit", "web.simulation.poll"]);
const release = releaseSha(process.env.NEXT_PUBLIC_SENTRY_RELEASE);
const runPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
const chunkPattern = /^(?:https?:\/\/[^/]+)?(\/_next\/static\/chunks\/[a-z0-9_.~\/-]+)(?:[?#].*)?$/i;

function safeRun(value: unknown): string | undefined {
  return typeof value === "string" && runPattern.test(value) ? value : undefined;
}

/** Return only the allowlisted error fields, or null for an unsupported event. */
export function scrubError(event: ErrorEvent): ErrorEvent | null {
  const code = event.tags?.error_code;
  if (typeof code !== "string" || !codes.has(code)) return null;
  const sha = releaseSha(event.release);
  const runId = safeRun(event.tags?.run_id);
  const step = event.tags?.step;
  const reason = event.tags?.reason;
  const errorType = event.tags?.exception_type;
  const httpStatus = event.tags?.http_status;
  const safeStep = typeof step === "string" && diagnosticSteps.has(step) ? step : undefined;
  const safeReason = typeof reason === "string" && reasons.has(reason) ? reason : undefined;
  const safeType = typeof errorType === "string" && errorTypes.has(errorType) ? errorType : undefined;
  const safeStatus = typeof httpStatus === "number" && Number.isInteger(httpStatus) && httpStatus >= 100 && httpStatus <= 599
    ? httpStatus : undefined;
  const scripts = new Set(typeof document === "undefined" ? [] : Array.from(document.scripts, (script) => script.src));
  const frames = (event.exception?.values ?? []).flatMap(({ stacktrace }) =>
    (stacktrace?.frames ?? []).flatMap(({ filename, lineno, colno }) => {
      const chunk = filename && scripts.has(filename) ? filename.match(chunkPattern)?.[1] : undefined;
      return chunk && typeof lineno === "number"
        ? [{ filename: chunk, lineno, colno: typeof colno === "number" ? colno : undefined }]
        : [];
    }));
  return {
    type: undefined, event_id: event.event_id, timestamp: event.timestamp, platform: "javascript", level: "error",
    message: code, fingerprint: [code, safeStep ?? "", safeReason ?? safeType ?? "", String(safeStatus ?? "")],
    release: sha,
    tags: {
      error_code: code, ...(runId && { run_id: runId }), ...(sha && { release: sha }),
      ...(safeStep && { step: safeStep }), ...(safeReason && { reason: safeReason }),
      ...(safeType && { exception_type: safeType }),
      ...(safeStatus && { http_status: safeStatus }),
    },
    ...(frames.length && { exception: { values: [{ type: safeType ?? code, stacktrace: { frames } }] } }),
  };
}

/** Return the allowlisted projection of a browser timing span. */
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

/** Initialize the browser error reporter and return whether it is available. */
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
    console.error("[CM] step=web.sentry status=failed error_code=SENTRY_INIT_FAILED");
    return false;
  }
}

/** Report an allowlisted browser failure with optional run and error context. */
export function reportWebFailure(code: string, runId?: string, error?: unknown,
                                 details: { step?: string; reason?: string; errorType?: string; httpStatus?: number } = {}) {
  if (!isInitialized() || !codes.has(code) || (details.httpStatus && details.httpStatus < 500)) return;
  const tags = { error_code: code, run_id: safeRun(runId), step: details.step, reason: details.reason,
    exception_type: details.errorType, http_status: details.httpStatus };
  try {
    if (error instanceof Error) captureException(error, { tags });
    else captureEvent({ message: code, tags });
  } catch {
    console.error("[CM] step=web.sentry status=failed error_code=SENTRY_CAPTURE_FAILED");
  }
}

/** Record the elapsed time for an allowlisted browser operation. */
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
