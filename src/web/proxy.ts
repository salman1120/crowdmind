/** Apply the app security headers and request nonce. */
import { NextResponse, type NextFetchEvent, type NextRequest } from "next/server";
import { sentryDsn } from "./lib/sentry-config";

const pageNames = new Map([
  ["/", "home"], ["/demo", "demo"], ["/status", "status"],
  ["/privacy", "privacy"], ["/share", "share"],
]);

function origin(value: string | undefined) {
  return value ? new URL(value).origin : undefined;
}

async function recordPageOpen(api: string, page: string) {
  try {
    await fetch(new URL(`/page-open/${page}`, api), {
      method: "POST",
      cache: "no-store",
      signal: AbortSignal.timeout(50_000),
    });
  } catch {
    // A cold or unavailable API should never interrupt page delivery.
  }
}

/** Forward the request with security headers and record full browser navigations. */
export function proxy(request: NextRequest, event: Pick<NextFetchEvent, "waitUntil">) {
  if (process.env.NODE_ENV === "development") return NextResponse.next();

  const { pathname } = request.nextUrl;
  const { headers: incoming } = request;
  const api = process.env.NEXT_PUBLIC_API_URL;
  if (api && request.method === "GET"
    && incoming.get("sec-fetch-mode") === "navigate" && incoming.get("sec-fetch-dest") === "document"
    && !["rsc", "next-router-prefetch", "purpose", "sec-purpose"].some((name) => incoming.has(name))) {
    event.waitUntil(recordPageOpen(api, pageNames.get(pathname) ?? "other"));
  }
  const demo = pathname === "/demo" || pathname === "/demo/";
  const nonce = btoa(crypto.randomUUID());
  const turnstile = !demo && process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim()
    ? " https://challenges.cloudflare.com" : "";
  const connections = demo ? "" : [
    origin(api), origin(process.env.NEXT_PUBLIC_SUPABASE_URL),
    sentryDsn(process.env.NEXT_PUBLIC_SENTRY_DSN)?.origin,
  ].filter(Boolean).join(" ");
  const policy = [
    "default-src 'self'",
    demo ? "script-src 'self' 'unsafe-inline'" : `script-src 'self' 'nonce-${nonce}'${turnstile}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    demo ? "connect-src 'none'" : `connect-src 'self' ${connections}${turnstile}`.trim(),
    `frame-src ${turnstile.trim() || "'none'"}`,
    "frame-ancestors 'none'",
    "object-src 'none'",
    "base-uri 'none'",
    demo ? "form-action 'none'" : "form-action 'self'",
  ].join("; ");

  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  response.headers.set("X-Frame-Options", "DENY");
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("Referrer-Policy", "no-referrer");
  return response;
}

export const config = {
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
