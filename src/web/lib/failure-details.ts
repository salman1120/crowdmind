/** Allowlisted HTTP and protocol failure metadata. */
/** Represent a failed API response by HTTP status without storing its body. */
export class ResponseFailure extends Error {
  constructor(readonly httpStatus: number) {
    super("Request rejected");
  }
}

/** Identify an invalid API payload using a safe reason code. */
export class ProtocolFailure extends Error {
  constructor(readonly reason: "timeout" | "content_type" | "invalid_payload" | "unexpected_eof" | "frame_too_large") {
    super("Invalid or interrupted response");
  }
}

/** Extract safe diagnostic fields from an unknown failure. */
export function failureDetails(error: unknown) {
  if (error instanceof ResponseFailure) return { reason: "http", httpStatus: error.httpStatus };
  if (error instanceof ProtocolFailure) return { reason: error.reason };
  if (error instanceof SyntaxError) return { reason: "invalid_json", errorType: "SyntaxError" };
  if (error instanceof TypeError) return { reason: "type_error", errorType: "TypeError" };
  if (typeof DOMException !== "undefined" && error instanceof DOMException) {
    return { reason: error.name === "TimeoutError" ? "timeout" : error.name === "AbortError" ? "aborted" : "dom_error",
      errorType: "DOMException" };
  }
  if (error instanceof Error) return { reason: "exception", errorType: "Error" };
  return error === undefined ? {} : { reason: "non_error_rejection" };
}
