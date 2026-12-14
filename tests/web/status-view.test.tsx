import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { StatusView } from "../../src/web/components/status-view";

it("shows anonymous counters and distinguishes unavailable telemetry from zero", () => {
  render(<StatusView snapshot={{ api_health: "ok", version: "a123bcde", live_mode: true, active_runs: 0,
    max_active_runs: 5, runs_today_utc: null, models: [{model: "gpt-oss", daily_token_percent: 0}],
    gemini_configured: false }} />);
  expect(screen.getByText("0 of 5")).toBeTruthy();
  expect(screen.getByText("0% of free limit")).toBeTruthy();
  expect(screen.getByText("Unavailable")).toBeTruthy();
});

it("shows the measured accuracy and explains the panel even when status is unavailable", () => {
  render(<StatusView snapshot={null} failed />);
  const details = within(screen.getByRole("region", { name: "About accuracy" }));
  expect(details.getByText(/17 right \(56.7%\)/)).toBeTruthy();
  expect(details.getByText(/95% Wilson interval/)).toBeTruthy();
});
