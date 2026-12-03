"use client";

import { useEffect, useState } from "react";

import { StatusView, type StatusSnapshot } from "./status-view";

export default function StatusPage() {
  const [snapshot, setSnapshot] = useState<StatusSnapshot | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const api = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");
    async function refresh() {
      try {
        const response = await fetch(`${api}/status`, { signal: controller.signal, credentials: "omit" });
        if (!response.ok) throw new Error("Status unavailable");
        setSnapshot(await response.json());
        setFailed(false);
      } catch {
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
