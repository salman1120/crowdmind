"use client";

import { useEffect } from "react";
import { log } from "./telemetry";

export default function GlobalError({ error, reset }: { error: Error; reset: () => void }) {
  useEffect(() => {
    log("error", "web.render.root", "failed", { code: "WEB_RENDER_FAILED", error });
  }, [error]);

  return (
    <html lang="en">
      <body>
        <main>
          <h1>Crowd Mind couldn’t load</h1>
          <button type="button" onClick={reset}>Try again</button>
        </main>
      </body>
    </html>
  );
}
