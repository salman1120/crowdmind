/** Build-time release metadata for the Next.js application. */
import { execFileSync } from "node:child_process";
import type { NextConfig } from "next";
import { releaseSha, sentryDsn } from "./lib/sentry-config";

function gitRelease() {
  const configured = releaseSha(process.env.NEXT_PUBLIC_SENTRY_RELEASE ?? process.env.VERCEL_GIT_COMMIT_SHA);
  if (configured || !sentryDsn(process.env.NEXT_PUBLIC_SENTRY_DSN)) return configured ?? "";
  try {
    return releaseSha(execFileSync("git", ["rev-parse", "HEAD"], {
      encoding: "utf8", timeout: 1000, stdio: ["ignore", "pipe", "ignore"],
    }).trim()) ?? "";
  } catch {
    return "";
  }
}

export default { env: { NEXT_PUBLIC_SENTRY_RELEASE: gitRelease() } } satisfies NextConfig;
