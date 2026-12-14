"use client";

/** Recoverable error boundary for App Router routes. */
import { useEffect } from "react";
import { log } from "../../lib/telemetry";

/** Render a route error boundary with the supplied retry callback. */
export default function RouteError({ error, reset }: { error: Error; reset: () => void }) {
  useEffect(() => {
    log("error", "web.render", "failed", { code: "WEB_RENDER_FAILED", error });
  }, [error]);

  return (
    <main>
      <h1>This page couldn’t load</h1>
      <button type="button" onClick={reset}>Try again</button>
    </main>
  );
}
