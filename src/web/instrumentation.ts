import type { Instrumentation } from "next";
import { failureDetails } from "./app/failure-details";

export const onRequestError: Instrumentation.onRequestError = (error, _request, context) => {
  const { errorType, reason } = failureDetails(error);
  console.error([
    "[CM]", "step=web.server", "status=failed", "error_code=WEB_SERVER_FAILED",
    `operation=${context.routeType}`, ...(context.renderSource ? [`render_source=${context.renderSource}`] : []),
    ...(errorType ? [`exception_type=${errorType}`] : []), ...(reason ? [`reason=${reason}`] : []),
  ].join(" "));
};
