"use client";

import { useEffect, useState } from "react";

type ApiStatus = "checking" | "ok" | "down";

const apiUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000")
  .replace(/\/+$/, "");

export default function Home() {
  const [status, setStatus] = useState<ApiStatus>("checking");

  useEffect(() => {
    let active = true;

    async function checkHealth() {
      let nextStatus: ApiStatus = "down";

      try {
        const response = await fetch(`${apiUrl}/health`, {
          cache: "no-store",
          signal: AbortSignal.timeout(5000),
        });
        if (response.ok) {
          const data: { status?: unknown } | null = await response.json();
          if (data?.status === "ok") nextStatus = "ok";
        }
      } catch {
        // Network, timeout, and invalid responses all indicate a down API.
      }

      if (active) setStatus(nextStatus);
    }

    void checkHealth();
    return () => {
      active = false;
    };
  }, []);

  return (
    <main>
      <h1>Crowd Mind</h1>
      <p role="status">API {status}</p>
    </main>
  );
}
