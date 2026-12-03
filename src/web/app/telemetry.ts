import { reportWebFailure, reportWebTiming } from "./error-tracking";

type Level = "debug" | "info" | "warn" | "error";
const levels: Record<Level, number> = { debug: 10, info: 20, warn: 30, error: 40 };
const configured = process.env.NEXT_PUBLIC_LOG_LEVEL?.toLowerCase();
const threshold = configured === "warning" ? levels.warn : (
  configured && Object.hasOwn(levels, configured) ? levels[configured as Level] : levels.info
);
const runIdPattern = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;

export function log(
  level: Level,
  step: string,
  status: string | number,
  { runId, started, code }: { runId?: string; started?: number; code?: string } = {},
) {
  if (code && step !== "web.runtime") reportWebFailure(code, runId);
  if (started !== undefined) reportWebTiming(step, status, started, runId);
  if (levels[level] < threshold) return;
  const fields = [
    "[CM]", `step=${step}`, `status=${status}`,
    ...(runId && runIdPattern.test(runId) ? [`run_id=${runId}`] : []),
    ...(started === undefined ? [] : [`duration_ms=${Math.round(performance.now() - started)}`]),
    ...(code ? [`error_code=${code}`] : []),
  ];
  console[level](fields.join(" "));
}
