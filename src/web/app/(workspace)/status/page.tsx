"use client";

/** Server route for the public status snapshot. */
import { log } from "../../../lib/telemetry";
import { ResponseFailure } from "../../../lib/failure-details";
import { useEffect, useState } from "react";

import { StatusView, type StatusSnapshot } from "../../../components/status-view";

/** Load and display the public API status. */
export default function StatusPage() {
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const api = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");
    async function refresh() {
      try {
        const response = await fetch(`${api}/status`, { signal: controller.signal, credentials: "omit" });
        if (!response.ok) throw new ResponseFailure(response.status);
        setSnapshot(await response.json());
        setFailed(false);
      } catch (error) {
        if (!controller.signal.aborted) log("warn", "web.status", "failed", { code: "STATUS_UNAVAILABLE", error });
        if (!controller.signal.aborted) {
          setSnapshot(null);
          setFailed(true);
        }
      }
    }
    void refresh();
    const timer = setInterval(() => void refresh(), 30_000);
    return () => { controller.abort(); clearInterval(timer); };
  }, []);
  return <StatusView snapshot={snapshot} failed={failed} />;
}
