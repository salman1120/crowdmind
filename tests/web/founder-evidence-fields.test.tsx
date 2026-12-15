import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { FounderEvidenceFields } from "../../src/web/components/founder-evidence-fields";

it("links to a five-row sample and keeps its three-row format guide closed by default", () => {
  const { container } = render(<FounderEvidenceFields />);
  const sample = screen.getByRole("link", { name: "Download sample CSV" });
  expect(sample.getAttribute("href")).toBe("/founder-feedback-sample.csv");
  expect(sample.hasAttribute("download")).toBe(true);

  const { testPath } = expect.getState();
  if (!testPath) throw new Error("Vitest did not provide the test file path.");
  const samplePath = resolve(dirname(testPath), "../../src/web/public/founder-feedback-sample.csv");
  const file = readFileSync(samplePath, "utf8");
  const [header, ...rows] = file.trimEnd().split(/\r?\n/);
  expect(header).toBe("Feedback,Date");
  expect(rows).toHaveLength(5);
  for (const row of rows) expect(row).toMatch(/^".+",\d{4}-\d{2}-\d{2}$/);

  const guide = container.querySelector("details");
  expect(guide?.open).toBe(false);
  fireEvent.click(screen.getByText("Format", { selector: "summary" }));
  expect(guide?.open).toBe(true);
  const table = screen.getByRole("table", { name: "Example with invented customer feedback" });
  expect(within(table).getAllByRole("columnheader").map((column) => column.textContent)).toEqual(["Feedback", "Date"]);
  const exampleRows = within(table).getAllByRole("row").slice(1);
  expect(exampleRows).toHaveLength(3);
  expect(exampleRows.map((row) => {
    const [feedback, date] = within(row).getAllByRole("cell");
    return `"${feedback.textContent}",${date.textContent}`;
  })).toEqual(rows.slice(0, 3));
  expect(screen.getByText("Include a header row.")).toBeTruthy();
  expect(screen.getByText(/optional date column/)).toBeTruthy();
  expect(screen.getByText(/YYYY-MM-DD/)).toBeTruthy();
  expect(screen.getByText(/removed automatically/)).toBeTruthy();
});
