import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import DemoPage from "../../src/web/app/demo/page";
import recordings from "../../src/web/data/demo-runs.json";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("ships only live persona excerpts and original source URLs", () => {
  const variants = [...Object.values(recordings), ...(recordings.tiffin.revised ? [recordings.tiffin.revised] : [])];
  const placeholder = /demo0+\d|example\.demo|(?:^|\.)example\.(?:com|org|test)(?:\/|$)|[?&]id=100[1-5](?:&|$)/i;
  for (const run of variants) {
    expect(run.recorded_at).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(run.models.length).toBeGreaterThan(0);
    if (!run.result || !("customers" in run.result)) continue;
    expect(run.result.customers).toHaveLength(5);
    for (const persona of run.result.customers) {
      expect(persona.evidence_ref).toBeTruthy();
      expect(persona.citation?.quote?.trim()).toBeTruthy();
      expect(persona.citation?.is_fixture).toBe(false);
      if (persona.citation?.source === "founder") {
        expect(persona.citation.video_url).toBe("");
      } else {
        expect(persona.citation?.video_url).toMatch(/^https:\/\//);
        expect(persona.citation?.video_url).not.toMatch(placeholder);
      }
    }
  }
});

test("previews the learner report while keeping the recorded lesson read-only", () => {
  render(<DemoPage />);
  fireEvent.click(screen.getByRole("radio", { name: /Emergency fund tutorial/ }));
  expect(screen.getByRole("heading", { name: "What your report will show" })).toBeTruthy();
  expect(screen.getByText("Comprehension")).toBeTruthy();
  expect(screen.getByText("Flagged sentences")).toBeTruthy();
  expect(screen.getByText("Suggested rewrite")).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
});

test("replays each fixed example without network or persistent storage writes", async () => {
  vi.useFakeTimers();
  const unexpectedRequest = vi.fn(() => { throw new Error("The demo attempted a network request"); });
  vi.stubGlobal("fetch", unexpectedRequest);
  const xhr = vi.spyOn(XMLHttpRequest.prototype, "open").mockImplementation(unexpectedRequest);
  const storage = vi.spyOn(Storage.prototype, "setItem");
  render(<DemoPage />);
  expect(screen.queryByText(/Recorded from a real live run on/)).toBeNull();
  expect(screen.getByText(recordings.tiffin.idea.name).tagName).toBe("DD");
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getAllByRole("radio")).toHaveLength(Object.keys(recordings).length);
  const formNotice = screen.getByRole("note", { name: "Simulation accuracy" });
  expect(formNotice.nextElementSibling).toBe(screen.getByRole("button", { name: "Run simulation" }));
  const pick = (label: RegExp) => fireEvent.click(screen.getByRole("radio", { name: label }));
  const finish = async () => {
    // Each timer schedules the next frame after React renders.
    for (let i = 0; i < 70; i += 1) await act(() => vi.runOnlyPendingTimersAsync());
  };

  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  expect(screen.getByText(/Queued, 3 of 5/)).toBeTruthy();
  await act(() => vi.advanceTimersByTimeAsync(460));
  expect(screen.getByText(/Queued, 2 of 5/)).toBeTruthy();
  await finish();
  const reportNotice = screen.getByRole("heading", { name: "Purchase intent" }).closest(".report")?.firstElementChild;
  expect(reportNotice?.textContent).toBe(formNotice.textContent);
  expect(screen.getByText("This range reflects uncertainty within the simulated panel. Real customers may respond differently.")).toBeTruthy();
  const report = screen.getByRole("region", { name: "Customer panel" });
  expect(within(report).getAllByRole("article")).toHaveLength(5);
  expect(within(report).queryAllByText("Demo fixture")).toHaveLength(0);
  for (const customer of recordings.tiffin.result.customers) {
    expect(within(report).getByRole("link", { name: new RegExp(`for ${customer.name} `, "i") })
      .getAttribute("href")).toBe(customer.citation.video_url);
  }
  expect(screen.getByRole("button", { name: "Download PDF" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Download CSV" })).toBeTruthy();
  expect(screen.getByText("Confidence range")).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Panel debate" })).toBeTruthy();

  if (recordings.tiffin.revised) {
    fireEvent.click(screen.getByRole("button", { name: "Test this offer" }));
    await finish();
    expect(screen.getByRole("heading", { name: "Offer comparison" })).toBeTruthy();
  }

  pick(/Premium fitness app/);
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getByRole("region", { name: "Purchase intent" }).querySelector(".big-percent")?.textContent).toBe(`${recordings["fitness-low-intent"].result.buyPercent}%`);

  pick(/US fitness subscription/);
  expect(screen.getByText("Price (USD)")).toBeTruthy();
  expect(screen.queryByText(/Price \(INR/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getByText(`$${recordings["fitness-us"].result.report.better_offer.price_usd}`)).toBeTruthy();

  pick(/Fitness run timeout/);
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getByRole("alert").textContent).toContain(recordings["fitness-failure"].error.message);

  pick(/Fitness app with CSV/);
  expect(screen.getByText(/Sample CSV · fitness-feedback.csv/)).toBeTruthy();
  expect(document.querySelector('input[type="file"]')).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run simulation" }));
  await finish();
  expect(screen.getAllByText("Your data").length).toBeGreaterThan(0);

  pick(/Emergency fund tutorial/);
  expect(screen.getByText("Tutorial or article").tagName).toBe("DT");
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Run learner panel" }));
  await finish();
  expect(screen.getByRole("heading", { name: "Comprehension" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Comprehension" }).closest(".report")?.firstElementChild?.textContent).toBe(formNotice.textContent);
  const history = within(screen.getByRole("region", { name: "Run history" }));
  const expectedHistory = Object.keys(recordings).length + Number(Boolean(recordings.tiffin.revised));
  expect(history.getAllByRole("listitem")).toHaveLength(expectedHistory);
  fireEvent.click(history.getByRole("button", { name: "Office lunch delivery, complete" }));
  expect(screen.getByRole("heading", { name: "Purchase intent" })).toBeTruthy();
  fireEvent.click(history.getByRole("button", { name: /Remove Premium fitness app/ }));
  expect(history.getAllByRole("listitem")).toHaveLength(expectedHistory - 1);
  expect(unexpectedRequest).not.toHaveBeenCalled();
  expect(xhr).not.toHaveBeenCalled();
  expect(storage).not.toHaveBeenCalled();
});
