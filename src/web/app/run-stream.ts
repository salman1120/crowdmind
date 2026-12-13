import { log } from "./telemetry";
import { ResponseFailure, ProtocolFailure } from "./failure-details";

export type LiveEvent =
  | { kind: "progress"; seq: number; step: string; progress: number }
  | { kind: "reaction" | "debate_turn"; seq: number; name: string; text: string; decision: string; round?: number };

export type QueuePosition = { position: number; total: number; estimated_wait_seconds: number };
type RunStreamEvent = LiveEvent | { kind: "queue"; queue: QueuePosition };

export function parseEventFrame(frame: string): RunStreamEvent | "done" | null {
  const lines = frame.split(/\r?\n/);
  const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
  if (event === "done") return "done";
  const seq = Number(lines.find((line) => line.startsWith("id:"))?.slice(3).trim());
  try {
    const value: unknown = JSON.parse(lines.filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).trimStart()).join("\n"));
    if (!value || typeof value !== "object") return null;
    const data = value as Record<string, unknown>;
    if (event === "queue" && typeof data.position === "number" && typeof data.total === "number"
        && typeof data.estimated_wait_seconds === "number" && Number.isSafeInteger(data.position)
        && Number.isSafeInteger(data.total) && data.position >= 1 && data.position <= data.total
        && Number.isSafeInteger(data.estimated_wait_seconds) && data.estimated_wait_seconds >= 0) {
      return { kind: event, queue: { position: data.position, total: data.total,
        estimated_wait_seconds: data.estimated_wait_seconds } };
    }
    if (!Number.isSafeInteger(seq) || seq < 1) return null;
    if (event === "progress" && typeof data.step === "string" && typeof data.progress === "number") {
      return { kind: event, seq, step: data.step, progress: data.progress };
    }
    if ((event === "reaction" || event === "debate_turn") && typeof data.name === "string"
        && typeof data.text === "string" && typeof data.decision === "string") {
      return { kind: event, seq, name: data.name, text: data.text, decision: data.decision,
        round: typeof data.round === "number" ? data.round : undefined };
    }
  } catch {
    return null;
  }
  return null;
}

export async function readRunStream(url: string, token: string | undefined, signal: AbortSignal,
                                    receive: (event: RunStreamEvent) => void): Promise<void> {
  if (signal.aborted || typeof ReadableStream === "undefined" || typeof TextDecoder === "undefined") return;
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener("abort", abort, { once: true });
  let timeout: ReturnType<typeof setTimeout> | undefined;
  const watchdog = () => {
    clearTimeout(timeout);
    timeout = setTimeout(abort, 22_000);
  };
  watchdog();
  try {
    const response = await fetch(url, {
      headers: { Accept: "text/event-stream", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      cache: "no-store", signal: controller.signal,
    });
    if (!response.ok) throw new ResponseFailure(response.status);
    if (!response.body || !response.headers.get("Content-Type")?.includes("text/event-stream")) {
      throw new ProtocolFailure("content_type");
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let last = 0;
    try {
      for (;;) {
        watchdog();
        const { value, done } = await reader.read();
        if (done) throw new ProtocolFailure("unexpected_eof");
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() ?? "";
        if (buffer.length > 32_768) throw new ProtocolFailure("frame_too_large");
        for (const frame of frames) {
          if (!frame || frame.startsWith(":")) continue;
          const event = parseEventFrame(frame);
          if (!event) log("warn", "web.simulation.stream", "ignored_frame", { code: "RUN_STREAM_FRAME_INVALID" });
          if (event === "done") return;
          if (event?.kind === "queue") receive(event);
          else if (event && event.seq > last) {
            last = event.seq;
            receive(event);
          }
        }
      }
    } finally {
      void reader.cancel().catch(() => undefined);
    }
  } catch (error) {
    if (signal.aborted) return;
    if (controller.signal.aborted) throw new ProtocolFailure("timeout");
    throw error;
  } finally {
    clearTimeout(timeout);
    signal.removeEventListener("abort", abort);
    controller.abort();
  }
}
