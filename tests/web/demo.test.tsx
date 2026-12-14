import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import DemoPage from "../../src/web/app/demo/page";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("replays each fixed example without network or persistent storage writes", async () => {
  vi.useFakeTimers();
  const unexpectedRequest = vi.fn(() => { throw new Error("The demo attempted a network request"); });
  vi.stubGlobal("fetch", unexpectedRequest);
  const xhr = vi.spyOn(XMLHttpRequest.prototype, "open").mockImplementation(unexpectedRequest);
  const storage = vi.spyOn(Storage.prototype, "setItem");
  render(<DemoPage />);
  expect(screen.getByText("Demo — a recorded example. Sign in to run your own idea live.")).toBeTruthy();
  expect(screen.getByLabelText("Idea name")).toHaveProperty("readOnly", true);
  expect(screen.getAllByRole("radio")).toHaveLength(5);
  const pick = (label: RegExp) => fireEvent.click(screen.getByRole("radio", { name: label }));
  const finish = async () => {
    // Each timer schedules the next frame after React renders.
    for (let i = 0; i < 30; i += 1) await act(() => vi.runOnlyPendingTimersAsync());
  };

  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  expect(screen.getByText(/Queued, 3 of 5/)).toBeTruthy();
  await act(() => vi.advanceTimersByTimeAsync(460));
  expect(screen.getByText(/Queued, 2 of 5/)).toBeTruthy();
  await finish();
  const report = screen.getByRole("region", { name: "Customer panel" });
  expect(within(report).getAllByRole("article")).toHaveLength(5);
  expect(within(report).getAllByText("Demo fixture")).toHaveLength(5);
  expect(within(report).queryAllByRole("link")).toHaveLength(0);
  expect(screen.getAllByText("40%")[0]).toBeTruthy();
  expect(screen.getByRole("link", { name: /iBites/ })).toHaveProperty("href", "https://ibites.in/daily-meal-subscription");
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Download CSV" })).toBeTruthy();
  expect(screen.getByText("Confidence range")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Panel debate" })).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Test this offer" }));
  await finish();
  expect(screen.getByRole("heading", { name: "Offer comparison" })).toBeTruthy();

  pick(/Premium fitness app/);
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getByRole("region", { name: "Purchase intent" }).querySelector(".big-percent")?.textContent).toBe("0%");

  pick(/Fitness research failure/);
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getByRole("alert").textContent).toContain("Not enough relevant comments");

  pick(/Fitness app with CSV/);
  expect(screen.getByText(/Sample CSV · fitness-feedback.csv/)).toBeTruthy();
  expect(document.querySelector('input[type="file"]')).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getAllByText("Your data").length).toBeGreaterThan(0);

  pick(/Emergency fund tutorial/);
  fireEvent.click(screen.getByRole("button", { name: "Run learner panel" }));
  await finish();
  expect(screen.getByRole("heading", { name: "Comprehension" })).toBeTruthy();
  const history = within(screen.getByRole("region", { name: "Run history" }));
  expect(history.getAllByRole("listitem")).toHaveLength(6);
  fireEvent.click(history.getByRole("button", { name: /Office lunch delivery, revised offer, complete/ }));
  expect(screen.getByRole("heading", { name: "Offer comparison" })).toBeTruthy();
  fireEvent.click(history.getByRole("button", { name: /Remove Premium fitness app/ }));
  expect(history.getAllByRole("listitem")).toHaveLength(5);
  expect(unexpectedRequest).not.toHaveBeenCalled();
  expect(xhr).not.toHaveBeenCalled();
  expect(storage).not.toHaveBeenCalled();
});
