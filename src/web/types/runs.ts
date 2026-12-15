/** Request, run, and stream payloads used by the simulation workspace. */
import type { AIUsage, LearnerLevel, LearnerSimulation, OfferComparison, Simulation } from "./reports";

export type Idea = { name: string; description: string; price_inr?: string; target_customer: string; category?: string; market?: "India" | "United States"; price_usd?: string };
export type FounderUpload = { file: File; text_column: number; date_column: number | null };
export type LearnerLesson = { article: string; level: LearnerLevel };
export type Submission = { idea: Idea; upload?: FounderUpload } | { sourceRunId: string; title: string }
  | { lesson: LearnerLesson };
export type WorkspaceMode = "product" | "learners";

export type SimulationError = {
  code?: string;
  message: string;
  fields?: Record<string, string>;
  retry_after_seconds?: number | null;
};

export interface Run {
  status: "queued" | "running" | "succeeded" | "failed";
  current_step: string | null;
  queue?: QueuePosition | null;
  progress: number;
  result: Simulation | LearnerSimulation | null;
  simulation_kind?: WorkspaceMode;
  ai_usage?: AIUsage | null;
  offer_comparison?: OfferComparison | null;
  can_test_offer?: boolean;
  share_available?: boolean;
  failure_message: string | null;
  failure_code?: string | null;
  retry_after_seconds?: number | null;
}

export interface RunSummary {
  id: string;
  idea_name: string;
  status: Run["status"];
  simulation_kind?: WorkspaceMode;
  created_at: string;
  display_price?: string;
}

export type LiveEvent =
  | { kind: "progress"; seq: number; step: string; progress: number }
  | { kind: "reaction" | "debate_turn"; seq: number; name: string; text: string; decision: string; round?: number };

export interface QueuePosition {
  position: number;
  total: number;
  estimated_wait_seconds: number;
}
export type RunStreamEvent = LiveEvent | { kind: "queue"; queue: QueuePosition };

export type ApiStatus = "checking" | "ok" | "down";
export type RunProgress = Pick<Run, "current_step" | "progress" | "queue">;
export type DisplayReport = (Simulation | LearnerSimulation)
  & Pick<Run, "ai_usage" | "offer_comparison" | "can_test_offer" | "share_available">;
export interface CurrentRunEvents {
  run: string;
  items: LiveEvent[];
}
export interface RunHistoryResponse {
  items: RunSummary[];
}
export interface AcceptedRun {
  runId: string;
  cachedRun?: Run & { idea_name: string };
}

export type RunQuota = { limit: number; remaining: number; nextAt: number | null };
export type QuotaResponse = { limit: number; remaining: number; next_slot_in_seconds: number | null };
