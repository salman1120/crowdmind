import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = { title: "Privacy | Crowd Mind" };

export default function PrivacyPage() {
  return (
    <main className="privacy-page">
      <Link href="/">Back to Crowd Mind</Link>
      <article className="card">
        <h1>Privacy</h1>
        <p>Supabase handles email sign-in. Crowd Mind stores your idea, run status, and report in private
          history visible only to you. We keep your runs and reports until you delete them.</p>
        <h2>What we share</h2>
        <p>For live runs, Groq or the configured Gemini fallback receives the idea details and redacted
          YouTube excerpts needed for the simulation. Model requests exclude your account email, user ID,
          and credentials. We discard YouTube author and channel IDs and mask email addresses and phone
          numbers in source comments.</p>
        <p>Cloudflare embeds redacted excerpts and a category query. Qdrant stores the vectors with
          internal IDs, category, and creation time. Redis stores cache metadata and opaque rate-limit keys.</p>
        <h2>How long we keep data</h2>
        <p>Shared comment batches and vectors are used for up to 24 hours, and quota records count for
          one hour. Background cleanup removes them after those windows. After 30 days, it removes
          YouTube quote text from reports while keeping the video links and results.</p>
        <h2>Delete a simulation</h2>
        <p>Choose Delete in Run history and confirm. This permanently removes your run and report.
          Shared research data and your existing hourly quota charge follow their own retention windows.</p>
      </article>
    </main>
  );
}
