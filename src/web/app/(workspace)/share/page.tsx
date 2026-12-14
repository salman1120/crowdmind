"use client";

/** Client route for loading a signed public report. */
import { log } from "../../../lib/telemetry";
import { ResponseFailure } from "../../../lib/failure-details";
import { useEffect, useState } from "react";
import { Report } from "../../../components/reports/report";
import type { Simulation } from "../../../types/reports";

/** Read a share token from the URL and render the public report or error. */
export default function SharedReportPage() {
  const [report, setReport] = useState<Simulation | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const token = window.location.hash.slice(1);
    if (!token) {
      setUnavailable(true);
      return;
    }
    const api = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");
    fetch(`${api}/shared/report`, {
      method: "POST", credentials: "omit", cache: "no-store", signal: controller.signal,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
    }).then(async (response) => {
      if (!response.ok) throw new ResponseFailure(response.status);
      setReport(await response.json());
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        log("warn", "web.share.read", "failed", { code: "SHARE_READ_FAILED", error });
        setUnavailable(true);
      }
    });
    return () => controller.abort();
  }, []);
  return <main className="public-page">
    <header className="public-page-header"><h1>Shared report</h1></header>
    {report ? <Report result={report} /> : <p role="status">
      {unavailable ? "This shared report is unavailable." : "Loading report…"}
    </p>}
  </main>;
}
