"use client";

/** Authenticated owner report download controls. */
import { log } from "../lib/telemetry";
import { ResponseFailure } from "../lib/failure-details";
import { Download } from "lucide-react";
import { useEffect, useRef, useState } from "react";

type ReportFormat = "pdf" | "csv";

/** Render the owner's report download controls for a run. */
export function ReportExports({ api, runId, accessToken }: { api: string; runId: string; accessToken?: string }) {
  const [pending, setPending] = useState<ReportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function download(format: ReportFormat) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setPending(format);
    setError(null);
    const label = format.toUpperCase();
    try {
      const response = await fetch(`${api}/runs/${encodeURIComponent(runId)}/export/${format}`, {
        cache: "no-store", credentials: "omit", signal: controller.signal,
        headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
      });
      if (!response.ok) throw new ResponseFailure(response.status);
      const blob = await response.blob();
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `crowd-mind-${runId}.${format}`;
      document.body.appendChild(anchor);
      try {
        anchor.click();
      } finally {
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (error) {
      if (!controller.signal.aborted) log("warn", `web.report.export.${format}`, "failed", { code: "REPORT_EXPORT_FAILED", error });
      if (!controller.signal.aborted) setError(`Couldn’t download the ${label}. Try again.`);
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(null);
    }
  }

  return <div className="report-exports" role="group" aria-label="Report downloads">
    {(["pdf", "csv"] as const).map((format) => (
      <button key={format} type="button" className="button secondary"
        aria-disabled={pending !== null} aria-busy={pending === format} data-pending={pending === format}
        onClick={() => void download(format)}>
        <Download size={16} aria-hidden="true" /> Download {format.toUpperCase()}
      </button>
    ))}
    <span className={error ? "report-export-error" : "sr-only"} role="status">
      {error ?? (pending ? `Preparing ${pending.toUpperCase()} download` : "")}
    </span>
  </div>;
}
