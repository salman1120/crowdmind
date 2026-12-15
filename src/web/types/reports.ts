/** Customer panels, learner panels, citations, and report metadata. */

export type Decision = "BUY" | "NO";
export interface Citation { quote: string | null; video_url: string; is_fixture: boolean; source?: string | null; rating?: number | null;
  author?: string | null; license_name?: string | null }

export type SegmentTally = {
  label: string;
  total: number;
  before: { buy_count: number; buy_percent: number };
  after: { buy_count: number; buy_percent: number };
};

export type QualityScore = { score: number; note: string };
export type QualityCheck = {
  reason_support: QualityScore;
  objection_alignment: QualityScore;
  offer_fit: QualityScore;
  unsupported_persona_ids: number[];
};

export type Segmentation = Record<"city_tier" | "income_band" | "age_band", SegmentTally[]>;

export interface Simulation {
  buyPercent: number;
  launch_outlook?: { percent: number; reason: string } | null;
  confidence_range: { low_percent: number; high_percent: number };
  customers: Persona[];
  evidence?: {
    from_cache?: "exact" | "semantic" | null;
    search_phrase: string;
    city: string | null;
    city_search_used: boolean;
    video_count: number;
    has_hacker_news?: boolean;
    /** Flags present in saved reports and demo recordings from earlier versions. */
    has_play_store?: boolean;
    has_dataset?: boolean;
    has_app_store?: boolean;
    has_stack_exchange?: boolean;
    has_bluesky?: boolean;
    has_mastodon?: boolean;
    has_founder_evidence?: boolean;
    comment_count: number;
    city_mentions: number;
  } | null;
  report?: PanelReport | null;
}

export type OfferComparison = {
  original_before: { buy_percent: number };
  original_after: { buy_percent: number };
  changes: { name: string; original: Decision; revised: Decision; original_reason: string; revised_reason: string }[];
};

export type LearnerLevel = "beginner" | "intermediate" | "advanced";
export type Understanding = "UNDERSTOOD" | "PARTIAL" | "LOST";
export type LearnerOpinion = { decision: Understanding; reason: string; confused_sentence: string | null };

export interface LearnerSimulation {
  mode: "learners";
  level: LearnerLevel;
  learners: { name: string; level: LearnerLevel; before: LearnerOpinion; after: LearnerOpinion }[];
  debate: LearnerOpinion[][];
  rewrite: { original: string; replacement: string; rationale: string };
}

export type UsageCounts = {
  input_tokens: number;
  output_tokens: number;
  model_calls: number;
  calls_with_usage: number;
};

export type AIUsage = UsageCounts & {
  mode: "live" | "mock";
  duration_ms: number;
  validation_retries: number;
  transport_retries: number;
  gemini_used: boolean;
  steps: (UsageCounts & { step: string; provider: "groq" | "workers_ai" | "gemini"; model: string })[];
};

export interface PersonaProfile {
  age: number;
  age_band: string;
  income_min_inr: number;
  income_max_inr: number;
  city_tier: string;
  work_status: string;
  occupation: string;
  budget_inr?: number | null;
  income_min_usd?: number | null;
  income_max_usd?: number | null;
  budget_usd?: number | null;
}

export interface Persona {
  name: string;
  decision: Decision;
  reason: string;
  citation?: Citation | null;
  profile?: PersonaProfile | null;
}

export interface PanelReport {
  before: { buy_percent: number };
  after: { buy_percent: number };
  segmentation?: Segmentation | null;
  quality_check?: QualityCheck | null;
  bias_flags?: { persona_id: number; blocker: string }[] | null;
  objections: { label: string; count: number; persona_ids?: number[] }[];
  better_offer: { summary: string; price_inr?: string | null; price_usd?: string | null };
  debate: { turns: { persona_id: number; text: string; decision: Decision }[] }[];
}
