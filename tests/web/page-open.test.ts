// @vitest-environment node
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { proxy } from "../../src/web/proxy";

const documentHeaders = { "sec-fetch-mode": "navigate", "sec-fetch-dest": "document" };
const fetchVisit = vi.fn<(url: URL, init: RequestInit) => Promise<Response>>();

function request(path: string, headers: HeadersInit, method = "GET") {
  const waitUntil = vi.fn<(work: Promise<void>) => void>();
  const response = proxy({
    nextUrl: new URL(path, "https://crowdmind.example"), method, headers: new Headers(headers),
  } as Parameters<typeof proxy>[0], { waitUntil });
  return { response, waitUntil };
}

beforeEach(() => {
  vi.stubEnv("NODE_ENV", "production");
  vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example");
  fetchVisit.mockReset().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal("fetch", fetchVisit);
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

test("forwards full loads and reloads site-wide with only an allowlisted page label", () => {
  const headers = { ...documentHeaders, cookie: "private-cookie", referer: "https://example/private" };
  expect(request("/?private=query", headers).waitUntil).toHaveBeenCalledTimes(1);
  const demo = request("/demo?report=fitness-us", headers);
  expect(demo.waitUntil).toHaveBeenCalledTimes(1);
  expect(demo.response.headers.get("Content-Security-Policy")).toContain("connect-src 'none'");
  expect(request("/demo?report=fitness-us", headers).waitUntil).toHaveBeenCalledTimes(1);
  for (const path of ["/status", "/privacy", "/share?token=private", "/unlisted/private"]) {
    expect(request(path, headers).waitUntil).toHaveBeenCalledTimes(1);
  }
  expect(fetchVisit.mock.calls.map(([url, init]) => [url.href, init.method, init.headers, init.body])).toEqual([
    ["https://api.example/page-open/home", "POST", undefined, undefined],
    ["https://api.example/page-open/demo", "POST", undefined, undefined],
    ["https://api.example/page-open/demo", "POST", undefined, undefined],
    ["https://api.example/page-open/status", "POST", undefined, undefined],
    ["https://api.example/page-open/privacy", "POST", undefined, undefined],
    ["https://api.example/page-open/share", "POST", undefined, undefined],
    ["https://api.example/page-open/other", "POST", undefined, undefined],
  ]);
});

test("ignores speculative loads, RSC requests and non-document traffic", () => {
  request("/", documentHeaders, "HEAD");
  request("/demo", {});
  request("/", { ...documentHeaders, "sec-fetch-dest": "iframe" });
  for (const name of ["rsc", "next-router-prefetch", "purpose", "sec-purpose"]) {
    request("/demo", { ...documentHeaders, [name]: "prefetch" });
  }
  expect(fetchVisit).not.toHaveBeenCalled();
});

test("serves the page and settles its background task when Render is unavailable", async () => {
  fetchVisit.mockRejectedValueOnce(new Error("network unavailable"));
  const { response, waitUntil } = request("/", documentHeaders);
  expect(response.status).toBe(200);
  await expect(waitUntil.mock.calls[0]?.[0]).resolves.toBeUndefined();
});
