import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import Home from "../../src/web/app/(workspace)/page";
import type { Simulation } from "../../src/web/types/reports";

type TestSession = { access_token: string; user: { id: string; email: string } };

const auth = vi.hoisted(() => ({
  onAuthStateChange: vi.fn<(callback: (event: string, session: TestSession | null) => void) => void>(),
  unsubscribe: vi.fn(),
}));

vi.mock("../../src/web/components/auth", () => ({
  localDemo: false,
  EmailLogin: () => <p>Sign in with email</p>,
  supabase: {
    auth: {
      onAuthStateChange(callback: Parameters<typeof auth.onAuthStateChange>[0]) {
        auth.onAuthStateChange(callback);
        return { data: { subscription: { unsubscribe: auth.unsubscribe } } };
      },
    },
  },
}));

const alice: TestSession = {
  access_token: "alice-token",
  user: { id: "alice", email: "alice@example.test" },
};
const bob: TestSession = {
  access_token: "bob-token",
  user: { id: "bob", email: "bob@example.test" },
};
const runId = "b427e453-3f2f-42d3-9f45-03a0c9cb4785";
const report: Simulation = {
  buyPercent: 60,
  confidence_range: { low_percent: 23, high_percent: 88 },
  customers: [{ name: "Anika", decision: "BUY", reason: "A predictable lunch budget." }],
};
const completeRun = { status: "succeeded", current_step: "report", progress: 100, result: report };
const quota = { limit: 3, remaining: 3, next_slot_in_seconds: null };
const idea = {
  name: "Lunchbox Club",
  description: "A weekday lunch subscription",
  target_customer: "Office workers in Pune",
  price_inr: "1799.00",
};

type Route = (path: string, request: RequestInit) => Response | Promise<Response> | undefined;

function stubFetch(route: Route) {
  const fetch = vi.fn(async (url: string, request: RequestInit = {}) => {
    const path = new URL(url).pathname;
    const response = route(path, request);
    if (response) return response;
    if (path === "/health") return Response.json({ status: "ok" });
    if (path === "/runs/quota") return Response.json(quota);
    if (path === "/runs") return Response.json({ items: [] });
    throw new Error(`Unexpected request to ${path}`);
  });
  vi.stubGlobal("fetch", fetch);
}

async function changeSession(session: TestSession) {
  await act(async () => auth.onAuthStateChange.mock.lastCall?.[0]("SIGNED_IN", session));
}

it("shows one demo entry in the signed-out workspace", async () => {
  stubFetch(() => undefined);
  render(<Home />);
  await act(async () => auth.onAuthStateChange.mock.lastCall?.[0]("INITIAL_SESSION", null));
  expect(screen.getAllByRole("link", { name: /demo/i })).toHaveLength(1);
  expect(screen.getByRole("link", { name: /try the demo/i }).getAttribute("href")).toBe("/demo");
  await changeSession(alice);
  expect(screen.queryByRole("link", { name: /try the demo/i })).toBeNull();
});

async function renderWorkspace() {
  const view = render(<Home />);
  await changeSession(alice);
  expect(screen.getByRole("button", { name: "Run simulation" })).toHaveProperty("disabled", false);
  return view;
}

it("places the accuracy notice directly above the run controls", async () => {
  stubFetch(() => undefined);
  await renderWorkspace();
  const notice = screen.getByRole("note", { name: "Simulation accuracy" });
  expect(notice.nextElementSibling).toBe(screen.getByRole("button", { name: "Run simulation" }));
  expect(notice.getAttribute("aria-live")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Learners" }));
  expect(screen.getByRole("note").nextElementSibling).toBe(screen.getByRole("button", { name: "Run learner panel" }));
});

async function submitIdea() {
  fireEvent.change(screen.getByLabelText("Idea name"), { target: { value: `  ${idea.name}  ` } });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: idea.description } });
  fireEvent.change(screen.getByLabelText("Target customer"), { target: { value: idea.target_customer } });
  fireEvent.change(screen.getByRole("textbox", { name: "Price (INR)" }), { target: { value: idea.price_inr } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Run simulation" })); });
}

function savedRun(id: string, name: string) {
  return { id, idea_name: name, status: "succeeded", created_at: "2026-11-28T08:00:00Z" };
}

beforeEach(() => {
  auth.onAuthStateChange.mockClear();
  auth.unsubscribe.mockClear();
});

describe("account changes", () => {
  it("clears the previous account’s open report and history on account change", async () => {
    stubFetch((path, request) => {
      const token = new Headers(request.headers).get("Authorization");
      if (path === "/runs") {
        return Response.json({
          items: token === "Bearer alice-token" ? [savedRun(runId, "Alice’s report")] : [],
        });
      }
      if (path === `/runs/${runId}`) return Response.json(completeRun);
    });
    await renderWorkspace();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Alice’s report/ })); });
    expect(screen.getByRole("heading", { name: "Purchase intent" })).toBeTruthy();

    await changeSession(bob);
    expect(screen.queryByRole("heading", { name: "Purchase intent" })).toBeNull();
    expect(screen.queryByText("Alice’s report")).toBeNull();
    expect(screen.getByText("Your runs will appear here.")).toBeTruthy();
  });

  it("ignores a successful submission response after the active account changes", async () => {
    const previous = Promise.withResolvers<Response>();
    const post = vi.fn((_request: RequestInit) => previous.promise);
    const poll = vi.fn();
    stubFetch((path, request) => {
      if (path === "/simulate") return post(request);
      if (path === `/runs/${runId}`) {
        poll();
        return Response.json(completeRun);
      }
    });
    await renderWorkspace();
    await submitIdea();
    expect(post).toHaveBeenCalledOnce();
    await changeSession(bob);
    expect(post.mock.calls[0][0].signal?.aborted).toBe(true);
    expect(screen.getByLabelText("Idea name")).toHaveProperty("value", "");
    await act(async () => previous.resolve(Response.json({ runId }, { status: 202 })));
    expect(poll).not.toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Purchase intent" })).toBeNull();
  });

  it("aborts and ignores delayed history and poll responses on account change", async () => {
    const oldHistory = Promise.withResolvers<Response>();
    const oldPoll = Promise.withResolvers<Response>();
    const requests: RequestInit[] = [];
    stubFetch((path, request) => {
      const token = new Headers(request.headers).get("Authorization");
      if (path === "/runs") {
        if (token === "Bearer refreshed-alice-token") {
          requests.push(request);
          return oldHistory.promise;
        }
        return Response.json({
          items: token === "Bearer bob-token" ? [savedRun("bob-run", "Bob’s run")] :
            [savedRun("alice-done", "Alice’s report"), savedRun("alice-waiting", "Alice’s other run")],
        });
      }
      if (path === "/runs/alice-done") return Response.json(completeRun);
      if (path === "/runs/alice-waiting") {
        requests.push(request);
        return oldPoll.promise;
      }
    });
    const view = await renderWorkspace();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Alice’s report/ })); });
    expect(screen.getByRole("heading", { name: "Purchase intent" })).toBeTruthy();

    await changeSession({ ...alice, access_token: "refreshed-alice-token" });
    expect(screen.getByRole("heading", { name: "Purchase intent" })).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Alice’s other run/ })); });
    expect(requests).toHaveLength(2);
    expect(requests.every(({ signal }) => signal?.aborted === false)).toBe(true);

    await changeSession(bob);
    expect(requests.every(({ signal }) => signal?.aborted === true)).toBe(true);
    await act(async () => {
      oldHistory.resolve(Response.json({ items: [savedRun("late", "Alice’s delayed history")] }));
      oldPoll.resolve(Response.json(completeRun));
    });
    expect(screen.getByRole("button", { name: /^Bob’s run/ })).toBeTruthy();
    expect(screen.queryByText(/Alice’s/)).toBeNull();
    expect(screen.queryByRole("heading", { name: "Purchase intent" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Ready when you are" })).toBeTruthy();

    view.unmount();
    expect(auth.unsubscribe).toHaveBeenCalledOnce();
  });
});

describe("run polling", () => {
  it("shows the model wait and refreshes the refunded allowance on failure", async () => {
    const poll = Promise.withResolvers<Response>();
    let remaining = 3;
    stubFetch((path) => {
      if (path === "/runs/quota") return Response.json({ ...quota, remaining });
      if (path === "/simulate") {
        remaining = 2;
        return Response.json({ runId }, { status: 202 });
      }
      if (path === `/runs/${runId}`) return poll.promise;
    });
    await renderWorkspace();
    await submitIdea();
    expect(screen.getByText("2 of 3 left")).toBeTruthy();

    const message = "The AI model is busy right now. Please try again in about a minute.";
    remaining = 3;
    await act(async () => poll.resolve(Response.json({
      status: "failed", current_step: "research", progress: 0, result: null,
      failure_code: "MODEL_BUSY", failure_message: message, retry_after_seconds: 8,
    })));

    expect(screen.getByRole("alert").textContent).toContain(message);
    expect(screen.getByText("Try again in 8 sec.")).toBeTruthy();
    expect(screen.getByText("3 of 3 left")).toBeTruthy();
  });

  it("backs off during outages, resets after progress, and stops at success", async () => {
    vi.useFakeTimers();
    const poll = vi.fn<() => Promise<Response>>()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockRejectedValueOnce(new TypeError("Network unavailable"))
      .mockResolvedValueOnce(Response.json({ status: "running", current_step: "debate", progress: 80 }))
      .mockResolvedValueOnce(Response.json(completeRun));
    stubFetch((path) => {
      if (path === "/simulate") return Response.json({ runId }, { status: 202 });
      if (path === `/runs/${runId}`) return poll();
    });
    await renderWorkspace();
    await submitIdea();
    expect(screen.getByText("Reconnecting to your run…")).toBeTruthy();
    expect(poll).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(3999));
    expect(poll).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(poll).toHaveBeenCalledTimes(2);
    await act(() => vi.advanceTimersByTimeAsync(7999));
    expect(poll).toHaveBeenCalledTimes(2);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(poll).toHaveBeenCalledTimes(3);
    expect(screen.getByText("Debate").closest("li")?.getAttribute("aria-current")).toBe("step");
    expect(screen.getByText("Your panel is working on the report…")).toBeTruthy();

    await act(() => vi.advanceTimersByTimeAsync(1999));
    expect(poll).toHaveBeenCalledTimes(3);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(screen.getByRole("heading", { name: "Purchase intent" })).toBeTruthy();
    expect(screen.getByText("23% – 88%")).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(30000));
    expect(poll).toHaveBeenCalledTimes(4);
  });

  it.each([
    {
      name: "a failed run",
      status: 200,
      body: { status: "failed", current_step: "research", progress: 0, result: null, failure_message: "Research failed." },
      message: "Research failed.",
    },
    {
      name: "a missing report",
      status: 200,
      body: { status: "succeeded", current_step: "report", progress: 100, result: null, failure_message: null },
      message: "This report is unavailable.",
    },
    {
      name: "a rejected history request",
      status: 404,
      body: { error: { message: "Run unavailable." } },
      message: "Run unavailable.",
    },
  ])("stops polling and shows an error for $name", async ({ status, body, message }) => {
    vi.useFakeTimers();
    const poll = vi.fn(() => Response.json(body, { status }));
    stubFetch((path) => {
      if (path === "/runs") return Response.json({ items: [savedRun(runId, "Past idea")] });
      if (path === `/runs/${runId}`) return poll();
    });
    await renderWorkspace();
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Past idea/ })); });
    expect(screen.getByRole("alert").textContent).toContain(message);
    expect(screen.getByRole("button", { name: "Run simulation" })).toHaveProperty("disabled", false);
    await act(() => vi.advanceTimersByTimeAsync(30000));
    expect(poll).toHaveBeenCalledOnce();
  });
});

describe("submission failures", () => {
  it("shows structured validation errors and preserves the draft", async () => {
    const submit = vi.fn((request: RequestInit) => Response.json({
      error: { message: "Check the idea details.", fields: { price_inr: "Enter a valid price." } },
    }, { status: 422 }));
    stubFetch((path, request) => path === "/simulate" ? submit(request) : undefined);
    await renderWorkspace();
    await submitIdea();

    expect(submit).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: "Bearer alice-token" },
    }));
    expect(JSON.parse(String(submit.mock.calls[0][0].body))).toEqual(idea);
    expect(screen.getByRole("alert").textContent).toContain("Check the idea details.");
    expect(screen.getByRole("alert").textContent).toContain("Price · Enter a valid price.");
    expect(screen.getByRole("textbox", { name: "Price (INR)" })).toHaveProperty("value", idea.price_inr);
  });

  it("points to history and refreshes quota after losing the response without retrying the POST", async () => {
    const allowance = vi.fn(() => Response.json(quota));
    const submit = vi.fn(async () => { throw new TypeError("Connection dropped"); });
    stubFetch((path) => {
      if (path === "/runs/quota") return allowance();
      if (path === "/simulate") return submit();
    });
    await renderWorkspace();
    await submitIdea();

    expect(screen.getByRole("alert").textContent).toContain(
      "Could not confirm submission. Check your run history before trying again.",
    );
    expect(screen.getByLabelText("Idea name")).toHaveProperty("value", `  ${idea.name}  `);
    expect(allowance).toHaveBeenCalledTimes(2);
    expect(submit).toHaveBeenCalledOnce();
  });
});

it("shows the queue position and estimated wait in the current run", async () => {
  const stream = new Response(
    'event: queue\ndata: {"position":2,"total":5,"estimated_wait_seconds":90}\n\n',
    { headers: { "Content-Type": "text/event-stream" } },
  );
  stubFetch((path) => {
    if (path === "/simulate") return Response.json({ runId }, { status: 202 });
    if (path.endsWith("/events")) return stream;
    if (path === `/runs/${runId}`) return Response.json({
      status: "queued", current_step: null, progress: 0,
      queue: { position: 2, total: 5, estimated_wait_seconds: 90 },
    });
  });
  await renderWorkspace();
  await submitIdea();
  expect(screen.getByText("Queued, 2 of 5, about 2 min")).toBeTruthy();
});

it.each([
  { market: "United States", currency: "USD", field: "price_usd", price: "19.99", display: "$19.99", suggested: "$17.99", offer: "17.99" },
  { market: "India", currency: "INR", field: "price_inr", price: "1799.00", display: "₹1799.00", suggested: "₹1,619.10", offer: "1619.10" },
])("submits and reopens a $currency report from History", async ({
  market, currency, field, price, display, suggested, offer,
}) => {
  const offerReport: Simulation = {
    ...report,
    report: {
      before: { buy_percent: 40 }, after: { buy_percent: 60 }, objections: [], debate: [],
      better_offer: {
        summary: "Offer an introductory discount.",
        ...(currency === "USD" ? { price_usd: offer } : { price_inr: offer }),
      },
    },
  };
  let submitted: unknown;
  stubFetch((path, request) => {
    if (path === "/simulate") {
      submitted = JSON.parse(String(request.body));
      return Response.json({ runId });
    }
    if (path === "/runs") return Response.json({
      items: [{ ...savedRun(runId, "Saved offer"), display_price: display }],
    });
    if (path === `/runs/${runId}`) return Response.json({ ...completeRun, result: offerReport });
  });
  await renderWorkspace();
  if (market === "United States") {
    fireEvent.click(screen.getByRole("button", { name: /launch market/i }));
    fireEvent.click(screen.getByRole("radio", { name: market }));
  }
  const input = screen.getByRole("textbox", { name: `Price (${currency})` });
  expect(input).toHaveProperty("required", true);
  expect(input.parentElement?.textContent).toBe(display[0]);
  expect(screen.getAllByRole("textbox", { name: /price/i })).toHaveLength(1);

  fireEvent.change(screen.getByLabelText("Idea name"), { target: { value: idea.name } });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: idea.description } });
  fireEvent.change(screen.getByLabelText("Target customer"), { target: { value: idea.target_customer } });
  fireEvent.change(input, { target: { value: price } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Run simulation" })); });
  expect(submitted).toEqual({
    name: idea.name, description: idea.description, target_customer: idea.target_customer, [field]: price,
    ...(market === "United States" ? { market } : {}),
  });
  await screen.findByText(suggested);
  const history = await screen.findByRole("button", { name: /^Saved offer/ });
  expect(history.textContent).toContain(display);
  await act(async () => { fireEvent.click(history); });
  expect(await screen.findByText(suggested)).toBeTruthy();
});
