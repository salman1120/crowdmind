import { initErrorTracking, reportWebFailure } from "./app/error-tracking";

if (initErrorTracking()) {
  window.addEventListener("error", (event) => reportWebFailure("UNCAUGHT_ERROR", undefined, event.error));
  window.addEventListener("unhandledrejection", (event) =>
    reportWebFailure("UNHANDLED_REJECTION", undefined, event.reason));
}
