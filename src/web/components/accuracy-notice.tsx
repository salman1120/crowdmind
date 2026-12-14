/** Shared accuracy notice for simulation controls and reports. */
import { Info } from "lucide-react";

/** Explain how to interpret AI results and link to the measured accuracy limitations. */
export function AccuracyNotice() {
  return (
    <div className="accuracy-notice" role="note" aria-label="Simulation accuracy">
      <Info size={16} aria-hidden="true" />
      <p>
        Built on free-tier AI models (Groq GPT-OSS, Cloudflare Workers AI). Results are a directional signal, not a forecast — validate with real customers before big decisions.{" "}
        <a href="/status#accuracy">About accuracy</a>
      </p>
    </div>
  );
}
