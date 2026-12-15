import { act, fireEvent, render, screen } from "@testing-library/react";
import { type ComponentProps, useEffect } from "react";
import { expect, it, vi } from "vitest";
import { EmailLogin } from "../../src/web/components/auth";

let deferChallengeScript = false;
let notifyChallengeReady: (() => void) | undefined;

vi.mock("next/script", () => ({
  default: function ChallengeScript({ onReady }: { onReady: () => void }) {
    useEffect(() => {
      if (!deferChallengeScript) {
        onReady();
        return;
      }
      notifyChallengeReady = onReady;
      return () => { notifyChallengeReady = undefined; };
    }, []);
    return null;
  },
}));

it("mounts the attached challenge after a delayed script becomes ready", () => {
  deferChallengeScript = true;
  try {
    const client = { auth: {} } as ComponentProps<typeof EmailLogin>["client"];
    vi.stubGlobal("turnstile", undefined);
    render(<EmailLogin client={client} />);
    const send = screen.getByRole("button", { name: "Send code" });
    expect(send).toHaveProperty("disabled", true);

    const renderWidget = vi.fn((element: HTMLElement, _options: ChallengeOptions) => {
      expect(element.isConnected).toBe(true);
      return "widget-1";
    });
    vi.stubGlobal("turnstile", { render: renderWidget, remove: vi.fn() });
    expect(notifyChallengeReady).toBeTypeOf("function");
    act(() => notifyChallengeReady?.());
    expect(renderWidget).toHaveBeenCalledTimes(1);
    expect(send).toHaveProperty("disabled", true);
    act(() => renderWidget.mock.calls[0][1].callback("challenge-token"));
    expect(send).toHaveProperty("disabled", false);
  } finally {
    deferChallengeScript = false;
  }
});

type ChallengeOptions = {
  callback: (token: string) => void;
  "expired-callback": () => void;
  "error-callback": () => void;
};

function renderLogin() {
  const signInWithOtp = vi.fn().mockResolvedValue({ error: null });
  const verifyOtp = vi.fn().mockResolvedValue({ error: null });
  const client = { auth: { signInWithOtp, verifyOtp } } as unknown as ComponentProps<typeof EmailLogin>["client"];
  const turnstile = {
    render: vi.fn((_element: HTMLElement, _options: ChallengeOptions) => "widget-1"),
    remove: vi.fn(),
    reset: vi.fn(),
  };
  vi.stubGlobal("turnstile", turnstile);
  render(<EmailLogin client={client} />);
  const options = turnstile.render.mock.lastCall?.[1];
  if (!options) throw new Error("Expected the challenge widget to render");
  fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "ALICE@Example.TEST" } });
  return { signInWithOtp, verifyOtp, turnstile, options };
}

async function clickButton(name: string) {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name })); });
}

it("blocks expired challenges and resets the widget after a disposable email rejection", async () => {
  const { signInWithOtp, turnstile, options } = renderLogin();
  const send = screen.getByRole("button", { name: "Send code" });
  expect(send).toHaveProperty("disabled", true);
  act(() => options.callback("expired-token"));
  expect(send).toHaveProperty("disabled", false);
  act(() => options["expired-callback"]());
  expect(send).toHaveProperty("disabled", true);
  await clickButton("Send code");
  expect(signInWithOtp).not.toHaveBeenCalled();

  signInWithOtp.mockResolvedValueOnce({ error: { status: 403, message: "Disposable domain" } });
  act(() => options.callback("fresh-token"));
  await clickButton("Send code");
  expect(signInWithOtp).toHaveBeenCalledExactlyOnceWith({
    email: "alice@example.test",
    options: { captchaToken: "fresh-token" },
  });
  expect(screen.getByRole("alert").textContent).toBe("Use a non-disposable email address to continue.");
  expect(turnstile.reset).toHaveBeenCalledExactlyOnceWith("widget-1");
  expect(send).toHaveProperty("disabled", true);
  expect(screen.queryByLabelText("Verification code")).toBeNull();
});

it("keeps verification available after rejection and allows another code or email", async () => {
  const { verifyOtp, turnstile, options } = renderLogin();
  act(() => options.callback("valid-token"));
  await clickButton("Send code");
  expect(turnstile.remove).toHaveBeenCalledExactlyOnceWith("widget-1");
  expect(screen.getByText("Enter the six-digit code sent to alice@example.test.")).toBeTruthy();

  verifyOtp.mockResolvedValueOnce({ error: { status: 403, message: "Token has expired" } });
  const code = screen.getByLabelText("Verification code");
  fireEvent.change(code, { target: { value: "123456" } });
  await clickButton("Verify code");
  expect(verifyOtp).toHaveBeenNthCalledWith(1, { email: "alice@example.test", token: "123456", type: "email" });
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain("That code is invalid or expired. Try again or request a new code.");
  expect(alert.classList.contains("auth-error")).toBe(true);
  expect(alert.querySelector('svg[aria-hidden="true"]')).toBeTruthy();
  expect(code).toHaveProperty("value", "123456");

  fireEvent.change(code, { target: { value: "654321" } });
  await clickButton("Verify code");
  expect(verifyOtp).toHaveBeenNthCalledWith(2, { email: "alice@example.test", token: "654321", type: "email" });
  expect(screen.queryByRole("alert")).toBeNull();

  await clickButton("Change email or request a new code");
  expect(screen.getByLabelText("Email address")).toHaveProperty("value", "alice@example.test");
  expect(screen.getByRole("button", { name: "Send code" })).toHaveProperty("disabled", true);
  expect(turnstile.render).toHaveBeenCalledTimes(2);
});

it("reports sign-in transport failures and restores the form", async () => {
  const { signInWithOtp, options } = renderLogin();
  signInWithOtp.mockRejectedValueOnce(new TypeError("Network unavailable"));
  act(() => options.callback("valid-token"));
  await clickButton("Send code");
  expect(screen.getByRole("alert").textContent).toBe("Could not contact the sign-in service. Try again.");
  expect(screen.getByRole("group", { name: "Sign in with email" })).toHaveProperty("disabled", false);
});

it("blocks submission when the widget signals a challenge error", () => {
  const { options } = renderLogin();
  act(() => options.callback("invalidated-token"));
  act(() => options["error-callback"]());
  expect(screen.getByRole("alert").textContent).toBe("Could not verify the challenge. Reload the page to try again.");
  expect(screen.getByRole("button", { name: "Send code" })).toHaveProperty("disabled", true);
});
