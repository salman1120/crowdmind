import http from "k6/http";
import { sleep } from "k6";
import { scenario } from "k6/execution";
import { Rate, Trend } from "k6/metrics";

// Dedicated local harness only. Redirects are disabled for every request.
const base = "http://127.0.0.1:38090";
const groups = ["health", "status", "admission", "poll", "simulate_flow"];
const latency = Object.fromEntries(groups.map((group) => [group, new Trend(`${group}_ms`, true)]));
const errors = Object.fromEntries(groups.map((group) => [group, new Rate(`${group}_errors`)]));

export const options = {
  stages: [{ duration: "30s", target: 20 }, { duration: "2m30s", target: 20 }],
  maxRedirects: 0,
  summaryTrendStats: ["count", "p(95)"],
};

export function setup() {
  const probe = http.get(`${base}/_load/mock`, { timeout: "2s" });
  const status = http.get(`${base}/status`, { timeout: "2s" });
  if (probe.status !== 200 || probe.json("profile") !== "crowdmind-local-mock"
    || status.status !== 200 || status.json("live_mode") !== false) {
    throw new Error("Start the dedicated loopback mock harness before running this test.");
  }
}

function record(group, duration, ok) {
  latency[group].add(duration);
  errors[group].add(!ok);
}

function simulation(headers) {
  const started = Date.now();
  const accepted = http.post(`${base}/simulate`, JSON.stringify({
    name: "Lunchbox Club", description: "Weekday lunches for office teams",
    target_customer: "Office workers in Pune", price_inr: "1799.00",
  }), { headers, timeout: "5s", tags: { name: "simulate" } });
  const id = accepted.status === 202 ? accepted.json("runId") : "";
  const validId = typeof id === "string" && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(id);
  record("admission", accepted.timings.duration, validId);
  if (!validId) return record("simulate_flow", Date.now() - started, false);

  while (Date.now() - started < 10000) {
    const poll = http.get(`${base}/runs/${id}`, { headers, timeout: "3s", tags: { name: "run_detail" } });
    const state = poll.status === 200 ? poll.json("status") : null;
    const pending = state === "queued" || state === "running";
    const complete = state === "succeeded" && !!poll.json("result");
    record("poll", poll.timings.duration, pending || complete);
    if (!pending) return record("simulate_flow", Date.now() - started, complete);
    sleep(0.1);
  }
  record("simulate_flow", Date.now() - started, false);
}

export default function () {
  const headers = { "Content-Type": "application/json", "X-Load-Iteration": String(scenario.iterationInTest) };
  const health = http.get(`${base}/health`, { timeout: "3s" });
  record("health", health.timings.duration, health.status === 200 && health.json("status") === "ok");
  const status = http.get(`${base}/status`, { timeout: "3s" });
  const mock = status.status === 200 && status.json("live_mode") === false;
  record("status", status.timings.duration, mock);
  if (!mock) throw new Error("The loopback API stopped reporting mock mode.");
  simulation(headers);
  sleep(1);
}
