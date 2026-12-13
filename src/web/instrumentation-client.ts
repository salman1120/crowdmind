import { initErrorTracking } from "./app/error-tracking";
import { log } from "./app/telemetry";

initErrorTracking();
window.addEventListener("error", (event) =>
  log("error", "web.runtime", "failed", { code: "UNCAUGHT_ERROR", error: event.error }));
window.addEventListener("unhandledrejection", (event) =>
  log("error", "web.runtime", "failed", { code: "UNHANDLED_REJECTION", error: event.reason }));
