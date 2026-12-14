import { expect, it, vi } from "vitest";
import { parseEventFrame, readRunStream } from "../../src/web/lib/run-stream";

it("reassembles fragmented authenticated frames and ignores heartbeat comments", async () => {
  const encoder = new TextEncoder();
  const bytes = encoder.encode('id: 1\nevent: reaction\ndata: {"name":"Asha","decision":"BUY","text":"Worth ₹499"}\n\n: heartbeat\n\nevent: done\ndata: {}\n\n');
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += 7) controller.enqueue(bytes.slice(i, i + 7));
      controller.close();
    },
  });
  const mocked = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(stream, {
    headers: { "Content-Type": "text/event-stream" },
  }));
  try {
    const receive = vi.fn();
    await readRunStream("https://api.example/runs/1/events", "owner", new AbortController().signal, receive);
    expect(receive).toHaveBeenCalledExactlyOnceWith({ kind: "reaction", seq: 1, name: "Asha",
      decision: "BUY", text: "Worth ₹499", round: undefined });
    expect(mocked).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
      headers: { Accept: "text/event-stream", Authorization: "Bearer owner" },
    }));
    expect(parseEventFrame(": heartbeat")).toBeNull();
  } finally {
    mocked.mockRestore();
  }
});

it("accepts resumed events starting after the original checkpoint and completes cleanly", async () => {
  const resumed = new Response(
    'id: 18\nevent: progress\ndata: {"step":"report","progress":95}\n\nevent: done\ndata: {}\n\n',
    { headers: { "Content-Type": "text/event-stream" } },
  );
  const mocked = vi.spyOn(globalThis, "fetch").mockResolvedValue(resumed);
  try {
    const receive = vi.fn();
    await readRunStream("https://api.example/runs/1/events?after=17", "owner", new AbortController().signal, receive);
    expect(receive).toHaveBeenCalledExactlyOnceWith({ kind: "progress", seq: 18, step: "report", progress: 95 });
  } finally {
    mocked.mockRestore();
  }
});

it("delivers repeated queue updates without breaking journal sequencing", async () => {
  const headers = { "Content-Type": "text/event-stream" };
  const mocked = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response([
    'event: queue\ndata: {"position":2,"total":5,"estimated_wait_seconds":90}',
    ': heartbeat',
    'event: queue\ndata: {"position":1,"total":4,"estimated_wait_seconds":60}',
    'id: 1\nevent: progress\ndata: {"step":"research","progress":0}',
    'event: done\ndata: {}',
  ].join("\n\n") + "\n\n", { headers }));
  try {
    const receive = vi.fn();
    await readRunStream("https://api.example/runs/1/events", "owner", new AbortController().signal, receive);
    expect(receive.mock.calls.map(([item]) => item.kind)).toEqual(["queue", "queue", "progress"]);
    expect(receive.mock.calls[0][0].queue).toEqual({ position: 2, total: 5, estimated_wait_seconds: 90 });
  } finally {
    mocked.mockRestore();
  }
});

it("reports premature stream closure to the polling fallback", async () => {
  const mocked = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(": heartbeat\n\n", {
    headers: { "Content-Type": "text/event-stream" },
  }));
  try {
    await expect(readRunStream("https://api.example/events", undefined, new AbortController().signal, vi.fn()))
      .rejects.toMatchObject({ reason: "unexpected_eof" });
  } finally {
    mocked.mockRestore();
  }
});
