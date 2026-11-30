import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Report } from "../../src/web/app/run-view";

it("renders only canonical YouTube watch URLs as source links", () => {
  render(<Report result={{
    buyPercent: 50,
    confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [
      { name: "Asha", decision: "BUY", reason: "Convenient.", citation: {
        quote: "Convenient lunch.", video_url: "https://www.youtube.com/watch?v=abc123DEF45", is_fixture: false,
      } },
      { name: "Dev", decision: "NO", reason: "Too expensive.", citation: {
        quote: "Expensive lunch.", video_url: "https://www.youtube.com.evil.test/watch?v=abc123DEF45", is_fixture: false,
      } },
    ],
  }} />);
  expect(screen.getAllByRole("link", { name: /source video/i })).toHaveLength(1);
  expect(screen.getByRole("link", { name: /source video for asha/i }).getAttribute("href"))
    .toBe("https://www.youtube.com/watch?v=abc123DEF45");
  expect(screen.getByText("Expensive lunch.")).toBeTruthy();
});
