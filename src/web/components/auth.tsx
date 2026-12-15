"use client";

/** Supabase passwordless sign-in and local-demo detection. */
import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import { CircleAlert } from "lucide-react";
import Script from "next/script";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { log } from "../lib/telemetry";

const supabaseUrl = (process.env.NEXT_PUBLIC_SUPABASE_URL ?? "")
  .trim().replace(/\/+$/, "").replace(/\/rest\/v1$/, "");
const supabaseKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim();
const siteKey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim();

export const localDemo =
  process.env.NODE_ENV === "development" && !supabaseUrl && !supabaseKey;
export const supabase = supabaseUrl && supabaseKey ? createClient(supabaseUrl, supabaseKey) : null;

type Turnstile = {
  render: (container: HTMLElement, options: {
    sitekey: string;
    callback: (token: string) => void;
    "expired-callback": () => void;
    "error-callback": () => void;
  }) => string;
  remove: (id: string) => void;
  reset: (id: string) => void;
};
type TurnstileWindow = Window & { turnstile?: Turnstile };

/** Render the OTP sign-in flow for the configured Supabase client. */
export function EmailLogin({ client }: { client: SupabaseClient }) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"email" | "code">("email");
  const [captchaToken, setCaptchaToken] = useState("");
  const [scriptReady, setScriptReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const widget = useRef<HTMLDivElement>(null);
  const widgetId = useRef<string | null>(null);

  useEffect(() => {
    const turnstile = (window as TurnstileWindow).turnstile;
    if (!siteKey || !scriptReady || step !== "email" || !widget.current || !turnstile) return;
    const id = turnstile.render(widget.current, {
      sitekey: siteKey,
      callback: setCaptchaToken,
      "expired-callback": () => setCaptchaToken(""),
      "error-callback": () => {
        setCaptchaToken("");
        log("warn", "web.auth.challenge", "failed", { code: "CAPTCHA_FAILED" });
        setError("Could not verify the challenge. Reload the page to try again.");
      },
    });
    widgetId.current = id;
    return () => {
      turnstile.remove(id);
      widgetId.current = null;
    };
  }, [scriptReady, step]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const started = performance.now();
    const action = step === "email" ? "web.auth.send_otp" : "web.auth.verify_otp";
    log("info", action, "started");
    setBusy(true);
    setError("");
    try {
      if (step === "email") {
        const normalizedEmail = email.trim().toLowerCase();
        const { error: authError } = await client.auth.signInWithOtp({
          email: normalizedEmail,
          options: { captchaToken: captchaToken || undefined },
        });
        setCaptchaToken("");
        if (authError) {
          log("warn", action, authError.status ?? "failed", { started, code: "OTP_SEND_REJECTED", error: authError });
          const turnstile = (window as TurnstileWindow).turnstile;
          if (widgetId.current !== null) turnstile?.reset(widgetId.current);
          setError(
            authError.status === 403 && /disposable/i.test(authError.message)
              ? "Use a non-disposable email address to continue."
              : "Could not send a code. Check your email address or try again shortly.",
          );
          return;
        }
        setEmail(normalizedEmail);
        setStep("code");
        log("info", action, "succeeded", { started });
      } else {
        const { error: authError } = await client.auth.verifyOtp({
          email,
          token: code,
          type: "email",
        });
        log(authError ? "warn" : "info", action, authError ? (authError.status ?? "failed") : "succeeded", {
          started, code: authError ? "OTP_VERIFY_REJECTED" : undefined, error: authError,
        });
        if (authError) setError("That code is invalid or expired. Try again or request a new code.");
      }
    } catch (error) {
      log("error", action, "failed", { started, code: "AUTH_REQUEST_FAILED", error });
      setError("Could not contact the sign-in service. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card auth-card" onSubmit={submit}>
      <p className="sr-only" role="status">{busy ? (step === "email" ? "Sending code…" : "Verifying code…") : ""}</p>
      {siteKey && <Script src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
        onReady={() => setScriptReady(true)}
        onError={() => setError("Could not load the sign-in challenge. Reload to try again.")} />}
      <fieldset disabled={busy} aria-busy={busy}>
        <legend>Sign in with email</legend>
        {step === "email" ? (
          <>
            <label>Email address
              <input type="email" autoComplete="email" required value={email}
                onChange={(event) => setEmail(event.target.value)} />
            </label>
            {siteKey && <div ref={widget} />}
            <button className="button primary" data-pending={busy} disabled={Boolean(siteKey && !captchaToken)}>
              {busy ? "Sending code…" : "Send code"}
            </button>
          </>
        ) : (
          <>
            <p>Enter the six-digit code sent to {email}.</p>
            <label>Verification code
              <input inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}"
                maxLength={6} required value={code} onChange={(event) => setCode(event.target.value)} />
            </label>
            <button className="button primary" data-pending={busy}>
              {busy ? "Verifying code…" : "Verify code"}
            </button>
            <button className="button secondary" type="button" onClick={() => {
              setCode("");
              setError("");
              setStep("email");
            }}>Change email or request a new code</button>
          </>
        )}
        {error && <p className="auth-error" role="alert">
          <CircleAlert size={17} aria-hidden="true" />
          <span>{error}</span>
        </p>}
      </fieldset>
    </form>
  );
}
