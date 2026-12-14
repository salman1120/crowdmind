import { expect, it, vi } from "vitest";
import { scrubError } from "../../src/web/lib/error-tracking";
import { log } from "../../src/web/lib/telemetry";
import { ResponseFailure } from "../../src/web/lib/failure-details";

it("keeps the operation, reason, and status while dropping private browser context", () => {
  const secret = "founder@example.com token secret idea text";
  const result = scrubError({
    type: undefined,
    tags: { error_code: "REPORT_EXPORT_FAILED", step: "web.report.export.pdf", reason: "http",
      http_status: 503, user_id: secret },
    message: secret, extra: { idea: secret }, request: { url: secret, data: secret },
    exception: { values: [{ type: secret, value: secret }] },
  });
  expect(result?.tags).toEqual({
    error_code: "REPORT_EXPORT_FAILED", step: "web.report.export.pdf", reason: "http", http_status: 503,
  });
  for (const value of [result, scrubError({
    type: undefined,
    tags: { error_code: "REPORT_EXPORT_FAILED", step: secret, reason: secret, http_status: secret },
  })]) {
    expect(JSON.stringify(value)).not.toContain(secret);
  }
});

it("writes safe terminal diagnostics for HTTP and parsing failures", () => {
  const warning = vi.spyOn(console, "warn").mockImplementation(() => {});
  try {
    log("warn", "web.report.export.pdf", "failed", { code: "REPORT_EXPORT_FAILED", error: new ResponseFailure(503) });
    log("warn", "web.history", "failed", { code: "HISTORY_UNAVAILABLE", error: new SyntaxError("private response") });
    expect(warning).toHaveBeenCalledWith(expect.stringContaining("reason=http http_status=503"));
    expect(warning).toHaveBeenCalledWith(expect.stringContaining("reason=invalid_json exception_type=SyntaxError"));
    expect(JSON.stringify(warning.mock.calls)).not.toContain("private response");
  } finally {
    warning.mockRestore();
  }
});
