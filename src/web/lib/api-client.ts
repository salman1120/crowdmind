/** Shared API URL, request lifetime, and response decoding for the workspace. */
import type { DisplayReport, Run, SimulationError } from "../types/runs";
import { log } from "./telemetry";

/** Return the run report with owner-facing metadata, or null when absent. */
export function reportFromRun(run: Run): DisplayReport | null {
  return run.result ? {
    ...run.result, ai_usage: run.ai_usage, offer_comparison: run.offer_comparison,
    can_test_offer: run.can_test_offer, share_available: run.share_available,
  } : null;
}

/** Read a public API error envelope, falling back to the generic message for invalid JSON. */
export async function readError(response: Response): Promise<SimulationError> {
  const body: { error?: SimulationError } | null = await response.json().catch((error: unknown) => {
    log("warn", "web.api.response", response.status, { code: "API_ERROR_RESPONSE_INVALID", error });
    return null;
  });
  return body?.error ?? { message: "Simulation failed. Try again." };
}

/** Return an AbortSignal with a millisecond timeout and optional parent cancellation. */
export function requestSignal(timeout: number, parent?: AbortSignal): AbortSignal {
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

export const apiUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000")
  .replace(/\/+$/, "");
