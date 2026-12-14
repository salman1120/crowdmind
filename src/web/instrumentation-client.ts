/** Initialize browser instrumentation at application startup. */
import { initErrorTracking } from "./lib/error-tracking";
import { log } from "./lib/telemetry";

if (!/^\/demo\/?$/.test(window.location.pathname)) {
  initErrorTracking();
  window.addEventListener("error", (event) =>
    log("error", "web.runtime", "failed", { code: "UNCAUGHT_ERROR", error: event.error }));
  window.addEventListener("unhandledrejection", (event) =>
    log("error", "web.runtime", "failed", { code: "UNHANDLED_REJECTION", error: event.reason }));
}
