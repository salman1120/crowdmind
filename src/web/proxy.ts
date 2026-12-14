/** Apply the app security headers and request nonce. */
import { NextResponse, type NextRequest } from "next/server";
import { sentryDsn } from "./lib/sentry-config";

function origin(value: string | undefined) {
  return value ? new URL(value).origin : undefined;
}

/** Forward the request with the per-response nonce and set the security headers. */
export function proxy(request: NextRequest) {
  if (process.env.NODE_ENV === "development") return NextResponse.next();

  const demo = request.nextUrl.pathname === "/demo" || request.nextUrl.pathname === "/demo/";
  const nonce = btoa(crypto.randomUUID());
  const turnstile = !demo && process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim()
    ? " https://challenges.cloudflare.com" : "";
  const connections = demo ? "" : [
    origin(process.env.NEXT_PUBLIC_API_URL), origin(process.env.NEXT_PUBLIC_SUPABASE_URL),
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
