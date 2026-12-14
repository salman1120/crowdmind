/** Public privacy notice route. */
import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Privacy | Crowd Mind" };

/** Render the public privacy notice. */
export default function PrivacyPage() {
  return (
    <main className="privacy-page">
      <Link href="/">Back to Crowd Mind</Link>
      <article className="card">
        <h1>Privacy</h1>
        <p>Supabase handles email sign-in. Crowd Mind stores your idea, run status, and report in private
          history visible only to you. We keep your runs and reports until you delete them.</p>
        <p>Learner reports stay in your private history. They can contain exact sentences from your tutorial or article.
          The background job keeps the full text while it is running or recoverable.</p>
        <h2>What we share</h2>
        <p>If you create a product report share link, anyone with it can read the public version until it expires or you revoke it. Founder CSV quotes and account details stay private.</p>
        <p>For live runs, Groq or Cloudflare Workers AI receives the idea details and redacted
          excerpts from public research sources needed for the simulation. Model requests exclude your account email, user ID,
          and credentials. We keep Stack Exchange display names to credit the quoted authors. We keep the Bluesky handle as part of the cited post link. We discard other account metadata,
          author IDs, and channel IDs and mask email addresses and phone numbers in source text.</p>
        <p>For live learner runs, the model receives the pasted text with supported contact details and identifiers redacted.</p>
        <p>When optional tracing is enabled, Langfuse receives simulation step names, timing, status, token counts,
          and randomly generated trace identifiers. Traces exclude account and run identifiers, submitted text, and research data.</p>
        <p>Cloudflare embeds redacted excerpts and a category query. Qdrant stores the vectors with
          internal IDs, source, public item link, publication date, category, cache creation time, and App Store star ratings where available. Redis stores cache metadata and opaque rate-limit keys.</p>
        <h2>Private CSV evidence</h2>
        <p>If you attach a CSV, we redact contact details in the selected text column and send the excerpts to
          Cloudflare for retrieval. Relevant excerpts also go to the configured model for that run, and cited
          excerpts appear in your private report. We do not retain the original file or use it in other runs.
          Its vectors are removed after 24 hours or when you delete the run.</p>
        <h2>How long we keep data</h2>
        <p>Shared comment batches and vectors are used for up to 24 hours, and quota records count for
          one hour. Background cleanup removes them after those windows. After 30 days, it removes
          research quote text from product reports while keeping the source links and results.</p>
        <h2>Delete a simulation</h2>
        <p>Choose Delete in Run history and confirm. This permanently removes your run and report.
          Shared research data and your existing hourly quota charge follow their own retention windows.</p>
      </article>
    </main>
  );
}
