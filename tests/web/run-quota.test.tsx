import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { useRunQuota } from "../../src/web/hooks/use-run-quota";

const api = "http://localhost:8000";

it("keeps the server-enforced cooldown when a stale quota response arrives", async () => {
  vi.useFakeTimers();
  const stale = Promise.withResolvers<Response>();
  const fetch = vi.fn<(url: string, options: RequestInit) => Promise<Response>>()
    .mockReturnValueOnce(stale.promise)
    .mockResolvedValueOnce(Response.json({ limit: 3, remaining: 1, next_slot_in_seconds: null }));
  vi.stubGlobal("fetch", fetch);
  const { result } = renderHook(() => useRunQuota(api, true, "session-token"));
  const [url, request] = fetch.mock.calls[0];
  expect(url).toBe(`${api}/runs/quota`);
  expect(request.headers).toEqual({ Authorization: "Bearer session-token" });
  expect(request.signal?.aborted).toBe(false);

  act(() => result.current.markExhausted(3));
  expect(request.signal?.aborted).toBe(true);
  expect(result.current.quota?.remaining).toBe(0);
  await act(async () => {
    stale.resolve(Response.json({ limit: 3, remaining: 3, next_slot_in_seconds: null }));
  });
  expect(result.current.quota?.remaining).toBe(0);
  expect(result.current.unavailable).toBe(false);

  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(result.current.seconds).toBe(1);
  expect(fetch).toHaveBeenCalledOnce();
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(result.current.quota?.remaining).toBe(1);
  expect(result.current.seconds).toBeNull();
});
