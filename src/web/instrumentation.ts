/** Next.js server-side error instrumentation. */
import type { Instrumentation } from "next";
import { failureDetails } from "./lib/failure-details";

/** Record an allowlisted server error from Next.js request instrumentation. */
export const onRequestError: Instrumentation.onRequestError = (error, _request, context) => {
  const { errorType, reason } = failureDetails(error);
  console.error([
    "[CM]", "step=web.server", "status=failed", "error_code=WEB_SERVER_FAILED",
    `operation=${context.routeType}`, ...(context.renderSource ? [`render_source=${context.renderSource}`] : []),
    ...(errorType ? [`exception_type=${errorType}`] : []), ...(reason ? [`reason=${reason}`] : []),
  ].join(" "));
};
