import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { CitationQuote } from "../../src/web/components/reports/citation-quote";
import { Report } from "../../src/web/components/reports/report";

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
  expect(screen.queryByText("YouTube")).toBeNull();
});

it.each(["play_store", "dataset"])("renders a legacy %s citation without a link", (source) => {
  render(<CitationQuote name="Asha" citation={{
    source, quote: "Archived feedback.", video_url: "https://example.org/archived-review",
    is_fixture: false, rating: 4,
  }} />);
  expect(screen.getByText("Earlier source")).toBeTruthy();
  expect(screen.getByText("Archived feedback.")).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(/stars/)).toBeNull();
});

it("labels new citations and links a retained Hacker News item after its quote is cleared", () => {
  render(<Report result={{
    buyPercent: 50,
    confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [
      { name: "Ada", decision: "BUY", reason: "Convenient.", citation: {
        quote: null, video_url: "https://news.ycombinator.com/item?id=101", is_fixture: false, source: "hacker_news",
      } },
      { name: "Dev", decision: "NO", reason: "Too expensive.", citation: {
        quote: "Too expensive.", video_url: "https://www.youtube.com/watch?v=abc123DEF45",
        is_fixture: false, source: "youtube",
      } },
      { name: "Sam", decision: "NO", reason: "Too slow.", citation: {
        quote: "Too slow.", video_url: "https://news.ycombinator.com.evil.test/item?id=101",
        is_fixture: false, source: "hacker_news",
      } },
    ],
  }} />);
  expect(screen.getByText("YouTube")).toBeTruthy();
  expect(screen.getAllByText("Hacker News")).toHaveLength(2);
  expect(screen.getAllByRole("link", { name: /view on hacker news/i })).toHaveLength(1);
  expect(screen.getByRole("link", { name: /view on hacker news for ada/i }).getAttribute("href"))
    .toBe("https://news.ycombinator.com/item?id=101");
});

it("shows the App Store badge, star rating, and written review together", () => {
  render(<Report result={{
    buyPercent: 50,
    confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [{ name: "Asha", decision: "BUY", reason: "Reliable.", citation: {
      quote: "Helpful — Delivery always arrives on time.",
      video_url: "https://apps.apple.com/in/app/id123",
      is_fixture: false, source: "app_store", rating: 4,
    } }],
  }} />);
  expect(screen.getByText("App Store")).toBeTruthy();
  expect(screen.getByText("4/5 stars")).toBeTruthy();
  expect(screen.getByText("Helpful — Delivery always arrives on time.")).toBeTruthy();
  expect(screen.getByRole("link", { name: /view on app store/i }).getAttribute("href"))
    .toBe("https://apps.apple.com/in/app/id123");
});

it("attributes a Stack Exchange excerpt and links to the original post and license", () => {
  render(<Report result={{
    buyPercent: 50,
    confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [{ name: "Asha", decision: "BUY", reason: "Reliable.", citation: {
      quote: "A local cache works offline.", video_url: "https://stackoverflow.com/a/123",
      is_fixture: false, source: "stack_exchange", author: "Ada", license_name: "CC BY-SA 4.0",
    } }],
  }} />);
  expect(screen.getByText("Stack Exchange")).toBeTruthy();
  expect(screen.getByText(/Ada via Stack Exchange/)).toBeTruthy();
  expect(screen.getByRole("link", { name: "CC BY-SA" }).getAttribute("href"))
    .toBe("https://creativecommons.org/licenses/by-sa/4.0/");
  expect(screen.getByRole("link", { name: /view original post/i }).getAttribute("href"))
    .toBe("https://stackoverflow.com/a/123");
});

it("labels and links Bluesky and Mastodon posts", () => {
  render(<Report result={{
    buyPercent: 50,
    confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [
      { name: "Asha", decision: "BUY", reason: "Reliable.", citation: {
        quote: "Delivery is always on time.", video_url: "https://bsky.app/profile/demo.bsky.social/post/test",
        is_fixture: false, source: "bluesky",
      } },
      { name: "Dev", decision: "NO", reason: "Too expensive.", citation: {
        quote: "The price was expensive.", video_url: "https://mastodon.social/@demo/123",
        is_fixture: false, source: "mastodon",
      } },
    ],
  }} />);
  expect(screen.getByText("Bluesky")).toBeTruthy();
  expect(screen.getByText("Mastodon")).toBeTruthy();
  expect(screen.getAllByRole("link", { name: /view original post/i })).toHaveLength(2);
});

it("renders a sampled persona profile and private citation with no external link", () => {
  render(<Report result={{
    buyPercent: 50, confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [{ name: "Asha", decision: "BUY", reason: "Reliable.", profile: {
      age: 28, age_band: "25–29", income_min_inr: 25000, income_max_inr: 40000,
      city_tier: "Tier-2 city", work_status: "Salaried", occupation: "Manufacturing",
    }, citation: {
      quote: "The lunch arrived on time.", video_url: "https://www.youtube.com/watch?v=abc123DEF45",
      is_fixture: false, source: "founder",
    } }],
  }} />);
  expect(screen.getByText("28 · ₹25–40k/month · Tier-2 city")).toBeTruthy();
  expect(screen.getByText("Salaried · Manufacturing")).toBeTruthy();
  expect(screen.getByText("Your data")).toBeTruthy();
  expect(screen.getByText("The lunch arrived on time.")).toBeTruthy();
  expect(within(screen.getByRole("region", { name: "Customer panel" })).queryByRole("link")).toBeNull();
});

it("shows the offer budget and identifies a vote changed by the bias recheck", () => {
  render(<Report result={{
    buyPercent: 60, confidence_range: { low_percent: 20, high_percent: 80 },
    customers: [{ name: "Asha", decision: "NO", reason: "Delivery timing is uncertain.", profile: {
      age: 28, age_band: "25–29", income_min_inr: 25000, income_max_inr: 40000, budget_inr: 2500,
      city_tier: "Tier-2 city", work_status: "Salaried", occupation: "Clerical support worker",
    } }],
    report: {
      before: { buy_percent: 80 }, after: { buy_percent: 60 }, objections: [], debate: [],
      better_offer: { summary: "Add a guarantee.", price_inr: null },
      bias_flags: [{ persona_id: 1, blocker: "No delivery guarantee." }],
    },
  }} />);
  expect(screen.getByText("Offer budget ₹2,500")).toBeTruthy();
  expect(screen.getByText("Asha: No delivery guarantee.")).toBeTruthy();
  expect(screen.getByText("After recheck")).toBeTruthy();
});

it("shows the latest owner's usage details and omits the card for legacy reports", () => {
  const result = { buyPercent: 60, confidence_range: { low_percent: 20, high_percent: 80 }, customers: [] };
  const { rerender } = render(<Report result={result} />);
  expect(screen.queryByRole("heading", { name: "AI usage" })).toBeNull();
  const mock = {
    mode: "mock" as const, input_tokens: 0, output_tokens: 0, model_calls: 0, calls_with_usage: 0,
    duration_ms: 0, validation_retries: 0, transport_retries: 0, gemini_used: false, steps: [],
  };
  rerender(<Report result={result} usage={mock} />);
  expect(screen.getByRole("heading", { name: "AI usage" })).toBeTruthy();
  expect(screen.getByText("Mock")).toBeTruthy();
  expect(screen.getByText("0 s")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  rerender(<Report result={result} usage={{
    ...mock, mode: "live", input_tokens: 42, output_tokens: 18, model_calls: 2, calls_with_usage: 1,
    duration_ms: 4230, transport_retries: 1, gemini_used: true,
    steps: [{ step: "debate_round_1", provider: "gemini", model: "gemini-flash",
      input_tokens: 42, output_tokens: 18, model_calls: 2, calls_with_usage: 1 }],
  }} />);
  expect(screen.getByRole("table", { name: "Provider usage" })).toBeTruthy();
  expect(screen.getByText("gemini-flash")).toBeTruthy();
  expect(screen.getByText("4.23 s")).toBeTruthy();
  expect(screen.getByText("Token counts reported for 1 of 2 calls.")).toBeTruthy();
  expect(screen.queryByText("Mock")).toBeNull();
});

it("shows group rates and counts while omitting empty groups", () => {
  const row = { label: "Tier 2", total: 3, before: { buy_count: 1, buy_percent: 33 },
    after: { buy_count: 2, buy_percent: 67 } };
  render(<Report result={{
    buyPercent: 60, confidence_range: { low_percent: 20, high_percent: 80 }, customers: [],
    report: { before: { buy_percent: 40 }, after: { buy_percent: 60 }, objections: [], debate: [],
      better_offer: { summary: "Offer a trial.", price_inr: null },
      segmentation: { city_tier: [row, { ...row, label: "Empty", total: 0 }], income_band: [], age_band: [] },
    },
  }} />);
  expect(screen.getByRole("heading", { name: "Who would buy" })).toBeTruthy();
  expect(screen.getByText("2 of 3")).toBeTruthy();
  expect(screen.queryByText("Empty")).toBeNull();
});

it("shows judged results, attributed objections and changes for a revised offer", () => {
  const score = { score: 4, note: "Most reasons cite a concrete concern." };
  const result = {
    buyPercent: 80, confidence_range: { low_percent: 20, high_percent: 90 },
    customers: [{ name: "Asha", decision: "BUY" as const, reason: "The revised price fits." }],
    report: {
      before: { buy_percent: 60 }, after: { buy_percent: 80 },
      objections: [{ label: "High price", count: 1, persona_ids: [1] }], debate: [],
      better_offer: { summary: "Keep the trial.", price_inr: null },
      quality_check: { reason_support: score, objection_alignment: score, offer_fit: score,
        unsupported_persona_ids: [1] },
    },
  };
  const comparison = {
    original_before: { buy_percent: 40 }, original_after: { buy_percent: 40 },
    changes: [{ name: "Asha", original: "NO" as const, revised: "BUY" as const,
      original_reason: "The original price was high.", revised_reason: "The revised price fits." }],
  };
  const { rerender } = render(<Report result={result} comparison={comparison} />);
  expect(screen.getByRole("heading", { name: "Offer comparison" })).toBeTruthy();
  expect(screen.getByText("The original price was high.")).toBeTruthy();
  expect(screen.getByText(/Unsupported reasons flagged for Asha/)).toBeTruthy();
  expect(screen.getAllByText("4/5")).toHaveLength(3);
  expect(screen.queryByRole("button", { name: "Test this offer" })).toBeNull();
  rerender(<Report result={result} comparison={comparison} onTestOffer={() => undefined} />);
  expect(screen.getByRole("button", { name: "Test this offer" })).toBeTruthy();
});

it("shows learner verdicts, exact passages, debate and one rewrite using learner labels", () => {
  const partial = { decision: "PARTIAL" as const, reason: "The second clause is unclear.", confused_sentence: "Water cools,  forming drops." };
  const understood = { decision: "UNDERSTOOD" as const, reason: "The example helped.", confused_sentence: null };
  render(<Report result={{
    mode: "learners", level: "beginner",
    learners: [{name: "Mira", level: "beginner", before: partial, after: understood}],
    debate: [[understood]],
    rewrite: { original: partial.confused_sentence, replacement: "Cool water vapor forms drops.", rationale: "Makes the subject explicit." },
  }} />);
  expect(screen.getByRole("heading", { name: "Comprehension" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Learner debate" })).toBeTruthy();
  expect(screen.getByRole("heading", { name: "Most useful rewrite" })).toBeTruthy();
  expect(screen.getByText("Cool water vapor forms drops.")).toBeTruthy();
  expect(screen.getAllByText("Water cools,  forming drops.", { normalizer: (text) => text })).toHaveLength(2);
  expect(screen.queryByRole("heading", { name: "Purchase intent" })).toBeNull();
});
