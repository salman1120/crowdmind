/** Structured browser logging and safe error reporting. */
import { failureDetails } from "./failure-details";
import { reportWebFailure, reportWebTiming } from "./error-tracking";

type Level = "debug" | "info" | "warn" | "error";
const levels: Record<Level, number> = { debug: 10, info: 20, warn: 30, error: 40 };
const configured = process.env.NEXT_PUBLIC_LOG_LEVEL?.toLowerCase();
const threshold = configured === "warning" ? levels.warn : (
  configured && Object.hasOwn(levels, configured) ? levels[configured as Level] : levels.info
);
const runIdPattern = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;

/** Log a structured browser event with optional safe timing and error context. */
export function log(
  level: Level,
  step: string,
  status: string | number,
  { runId, started, code, error }: { runId?: string; started?: number; code?: string; error?: unknown } = {},
) {
  const details = failureDetails(error);
  const httpStatus = details.httpStatus ?? (typeof status === "number" ? status : undefined);
  if (code) reportWebFailure(code, runId, error, { step, ...details, httpStatus });
  if (started !== undefined) reportWebTiming(step, status, started, runId);
  if (levels[level] < threshold) return;
  const fields = [
    "[CM]", `step=${step}`, `status=${status}`,
    ...(runId && runIdPattern.test(runId) ? [`run_id=${runId}`] : []),
    ...(started === undefined ? [] : [`duration_ms=${Math.round(performance.now() - started)}`]),
    ...(code ? [`error_code=${code}`] : []),
    ...(details.reason ? [`reason=${details.reason}`] : []),
    ...(details.errorType ? [`exception_type=${details.errorType}`] : []),
    ...(details.httpStatus ? [`http_status=${details.httpStatus}`] : []),
  ];
  console[level](fields.join(" "));
}
