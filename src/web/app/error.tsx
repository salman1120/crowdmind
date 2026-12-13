"use client";

import { useEffect } from "react";
import { log } from "./telemetry";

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
