import { render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import SharedReportPage from "../../src/web/app/(workspace)/share/page";
import recordings from "../../src/web/data/demo-runs.json";

afterEach(() => {
  window.location.hash = "";
  vi.unstubAllGlobals();
});

it("puts the accuracy notice at the top of a loaded shared report", async () => {
  window.location.hash = "signed-report-token";
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(recordings.tiffin.result)));
  render(<SharedReportPage />);

  const notice = await screen.findByRole("note", { name: "Simulation accuracy" });
  expect(notice.parentElement?.firstElementChild).toBe(notice);
  expect(within(notice).getByRole("link", { name: "About accuracy" }).getAttribute("href")).toBe("/status#accuracy");
  expect(notice.textContent).toContain("Results are a directional signal, not a forecast");
});
