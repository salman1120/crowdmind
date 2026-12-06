import { ArrowDownRight, ArrowRight, ArrowUpRight, ChartNoAxesCombined, Check, CircleAlert, ExternalLink, Info, Lightbulb, ListFilter, MessageSquare, Search, Users, Vote } from "lucide-react";

type Decision = "BUY" | "NO";
type Citation = { quote: string | null; video_url: string; is_fixture: boolean; source?: string | null; rating?: number | null;
  author?: string | null; license_name?: string | null };

type SegmentTally = {
  label: string;
  total: number;
  before: { buy_count: number; buy_percent: number };
  after: { buy_count: number; buy_percent: number };
};

type QualityScore = { score: number; note: string };
type QualityCheck = {
  reason_support: QualityScore;
  objection_alignment: QualityScore;
  offer_fit: QualityScore;
  unsupported_persona_ids: number[];
};

type Segmentation = Record<"city_tier" | "income_band" | "age_band", SegmentTally[]>;

export type Simulation = {
  buyPercent: number;
  confidence_range: { low_percent: number; high_percent: number };
  customers: {
    name: string;
    decision: Decision;
    reason: string;
    citation?: Citation | null;
    profile?: { age: number; age_band: string; income_min_inr: number; income_max_inr: number;
      city_tier: string; work_status: string; occupation: string; budget_inr?: number | null } | null;
  }[];
  evidence?: {
    from_cache?: "exact" | "semantic" | null;
    search_phrase: string;
    city: string | null;
    city_search_used: boolean;
    video_count: number;
    has_hacker_news?: boolean;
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
  report?: {
    before: { buy_percent: number };
    after: { buy_percent: number };
    segmentation?: Segmentation | null;
    quality_check?: QualityCheck | null;
    bias_flags?: { persona_id: number; blocker: string }[] | null;
    objections: { label: string; count: number; persona_ids?: number[] }[];
    better_offer: { summary: string; price_inr: string | null };
    debate: { turns: { persona_id: number; text: string; decision: Decision }[] }[];
  } | null;
};

export type OfferComparison = {
  original_before: { buy_percent: number };
  original_after: { buy_percent: number };
  changes: { name: string; original: Decision; revised: Decision; original_reason: string; revised_reason: string }[];
};

export type LearnerLevel = "beginner" | "intermediate" | "advanced";
type Understanding = "UNDERSTOOD" | "PARTIAL" | "LOST";
type LearnerOpinion = { decision: Understanding; reason: string; confused_sentence: string | null };

export type LearnerSimulation = {
  mode: "learners";
  level: LearnerLevel;
  learners: { name: string; level: LearnerLevel; before: LearnerOpinion; after: LearnerOpinion }[];
  debate: LearnerOpinion[][];
  rewrite: { original: string; replacement: string; rationale: string };
};

const understandingLabel: Record<Understanding, string> = {
  UNDERSTOOD: "Understood", PARTIAL: "Partial", LOST: "Lost",
};

function UnderstandingBadge({ decision }: { decision: Understanding }) {
  const tone = { UNDERSTOOD: "vote-buy", PARTIAL: "shift", LOST: "vote-no" }[decision];
  return <span className={`chip ${tone}`}>{understandingLabel[decision]}</span>;
}

function LearnerReport({ result, usage }: { result: LearnerSimulation; usage?: AIUsage | null }) {
  const understood = result.learners.filter(({ after }) => after.decision === "UNDERSTOOD").length;
  const initialUnderstood = result.learners.filter(({ before }) => before.decision === "UNDERSTOOD").length;
  return <div className="report learner-report">
    <section className="card headline" aria-labelledby="comprehension-heading">
      <div className="headline-label"><ChartNoAxesCombined size={17} /><h3 id="comprehension-heading">Comprehension</h3></div>
      <div className="purchase-summary">
        <div><p className="big-percent">{understood}<span>/{result.learners.length}</span></p>
          <p className="metric-caption">Understood after debate</p></div>
        <div className="vote-comparison">
          <div><small>Before debate</small><strong>{initialUnderstood} of {result.learners.length}</strong></div>
          <div><small>Topic level</small><strong className="learner-level">{result.level}</strong></div>
        </div>
      </div>
    </section>
    <section className="card insight offer" aria-labelledby="rewrite-heading">
      <div className="insight-title"><Lightbulb size={18} /><h3 id="rewrite-heading">Most useful rewrite</h3></div>
      <div className="learner-rewrite">
        <div><h4>Original sentence</h4><blockquote>{result.rewrite.original}</blockquote></div>
        <div><h4>Suggested rewrite</h4><p>{result.rewrite.replacement}</p></div>
      </div>
      <p className="muted">{result.rewrite.rationale}</p>
    </section>
    <section aria-labelledby="learner-panel-heading">
      <div className="report-section-heading"><h3 id="learner-panel-heading">Learner panel</h3>
        <span className="muted">{result.learners.length} simulated learners</span></div>
      <div className="customers">
        {result.learners.map(({ name, level, before, after }) => <article key={name} className="card customer">
          <header><Avatar name={name} /><h4>{name}</h4><UnderstandingBadge decision={after.decision} /></header>
          <p className="muted learner-level">{level}</p>
          <div><strong>Initial reaction · {understandingLabel[before.decision]}</strong><p>{before.reason}</p>
            {before.confused_sentence && <div className="quote"><small>Confusing sentence</small><blockquote>{before.confused_sentence}</blockquote></div>}
          </div>
          <div><strong>After debate</strong><p>{after.reason}</p>
            {after.confused_sentence && after.confused_sentence !== before.confused_sentence &&
              <div className="quote"><small>Confusing sentence</small><blockquote>{after.confused_sentence}</blockquote></div>}
          </div>
        </article>)}
      </div>
    </section>
    <section aria-labelledby="learner-debate-heading">
      <div className="report-section-heading"><h3 id="learner-debate-heading">Learner debate</h3>
        <span className="muted">{result.debate.length} rounds</span></div>
      <div className="card timeline">{result.debate.map((round, number) => <section key={number} className="round">
        <h4>Round {number + 1}</h4><ol>{round.map((turn, index) => {
          const name = result.learners[index].name;
          return <li key={name}><Avatar name={name} /><div className="chat-message">
            <div><strong>{name}</strong><UnderstandingBadge decision={turn.decision} /></div>
            <p>{turn.reason}</p>
          </div></li>;
        })}</ol>
      </section>)}</div>
    </section>
    {usage && <UsageCard usage={usage} />}
  </div>;
}

type UsageCounts = {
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

export const steps = [
  { id: "research", label: "Research", completeAt: 33, icon: Search },
  { id: "personas", label: "Personas", completeAt: 66, icon: Users },
  { id: "initial_votes", label: "Reactions", completeAt: 78, icon: Vote },
  { id: "debate", label: "Debate", completeAt: 95, icon: MessageSquare },
  { id: "report", label: "Report", completeAt: 100, icon: ChartNoAxesCombined },
];

export function Stepper({ progress, loading, failed, learners = false }: {
  progress: { progress: number; current_step: string | null } | null;
  loading: boolean;
  failed: boolean;
  learners?: boolean;
}) {
  const learnerLabels: Record<string, string> = {research: "Read article", personas: "Learners", initial_votes: "Reactions", report: "Rewrite"};
  return <ol className="card stepper" aria-label="Simulation progress">
    {steps.map(({ id, label, completeAt, icon: Icon }) => {
      const complete = (progress?.progress ?? 0) >= completeAt;
      const current = !complete && progress?.current_step === id;
      const state = complete ? "complete" : current && failed ? "failed" : current && loading ? "active" : "pending";
      return <li key={id} className={`step ${state}`} aria-current={current ? "step" : undefined}>
        <span className="step-icon" aria-hidden="true">{complete ? <Check size={17} /> : state === "failed" ? <CircleAlert size={17} /> : <Icon size={17} />}</span>
        <span>{learners ? learnerLabels[id] ?? label : label}<span className="sr-only">, {state === "active" ? "in progress" : state}</span></span>
      </li>;
    })}
  </ol>;
}

function evidenceLabel(evidence: NonNullable<Simulation["evidence"]>, demo: boolean): string {
  if (demo) return `${evidence.comment_count} comments from the demo evidence for “${evidence.search_phrase}”.`;
  if (evidence.has_hacker_news || evidence.has_app_store || evidence.has_stack_exchange || evidence.has_bluesky || evidence.has_mastodon || evidence.has_founder_evidence || evidence.has_play_store || evidence.has_dataset) {
    const sources = [evidence.video_count ? "YouTube" : null, evidence.has_hacker_news ? "Hacker News" : null,
      evidence.has_app_store ? "App Store" : null, evidence.has_play_store ? "Play Store" : null,
      evidence.has_dataset ? "Offline dataset" : null, evidence.has_stack_exchange ? "Stack Exchange" : null,
      evidence.has_bluesky ? "Bluesky" : null, evidence.has_mastodon ? "Mastodon" : null, evidence.has_founder_evidence ? "your data" : null].filter(Boolean).join(" + ");
    const scope = evidence.city
      ? ` · ${evidence.city_mentions} of ${evidence.comment_count} comments mention ${evidence.city}`
      : "";
    return `${evidence.comment_count} comments from ${sources} · “${evidence.search_phrase}”${scope}`;
  }
  const base = `${evidence.comment_count} comments from ${evidence.video_count} YouTube videos · “${evidence.search_phrase}”`;
  if (!evidence.city) return `${base} · India-wide search`;
  return `${base} · ${evidence.city_search_used ? `Search focused on ${evidence.city}` : "India-wide search after a thin local match"} · ${evidence.city_mentions} of ${evidence.comment_count} comments mention ${evidence.city}`;
}

function Avatar({ name }: { name: string }) {
  return <span className="avatar" aria-hidden="true">{Array.from(name.trim())[0]?.toUpperCase() || "?"}</span>;
}

function VoteBadge({ decision }: { decision: Decision }) {
  return <span className={`chip vote-${decision.toLowerCase()}`}>{decision}</span>;
}

const citationSources: Record<string, { label: string; link?: string; url?: RegExp }> = {
  youtube: { label: "YouTube", link: "Source video", url: /^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/ },
  hacker_news: { label: "Hacker News", link: "View on Hacker News", url: /^https:\/\/news\.ycombinator\.com\/item\?id=[0-9]{1,16}$/ },
  app_store: { label: "App Store", link: "View on App Store", url: /^https:\/\/apps\.apple\.com\/in\/app\/id[0-9]{1,16}$/ },
  play_store: { label: "Play Store", link: "View on Play Store", url: /^https:\/\/play\.google\.com\/store\/apps\/details\?id=[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/ },
  dataset: { label: "Offline dataset" },
  stack_exchange: {
    label: "Stack Exchange", link: "View original post",
    url: /^https:\/\/(?:stackoverflow\.com|superuser\.com|askubuntu\.com|(?:apple|devops|cooking|fitness|money|travel)\.stackexchange\.com)\/[qa]\/[0-9]{1,16}$/,
  },
  bluesky: {
    label: "Bluesky", link: "View original post",
    url: /^https:\/\/bsky\.app\/profile\/[a-z0-9-]+(?:\.[a-z0-9-]+)+\/post\/[A-Za-z0-9_-]{1,64}$/,
  },
  mastodon: {
    label: "Mastodon", link: "View original post",
    url: /^https:\/\/(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+\/(?:@[A-Za-z0-9_.-]+\/|users\/[A-Za-z0-9_.-]+\/statuses\/)\d{1,30}$/,
  },
};

function CitationQuote({ citation, name }: { citation: Citation; name: string }) {
  const source = citation.source ?? "youtube";
  const metadata = Object.hasOwn(citationSources, source) ? citationSources[source] : undefined;
  const link = source === "youtube" && citation.quote === null ? "View on YouTube" : metadata?.link;
  const license = /^CC BY-SA (2\.5|3\.0|4\.0)$/.exec(citation.license_name ?? "")?.[1];
  const showDemo = citation.is_fixture && citation.quote !== null;
  return <div className="quote">
    {citation.quote !== null && <blockquote>{citation.quote}</blockquote>}
    {source === "founder" && <span className="chip citation-source">Your data</span>}
    {citation.source && metadata && <span className="chip citation-source">{metadata.label}</span>}
    {(source === "app_store" || source === "play_store") && citation.quote !== null && citation.rating != null && <span className="chip citation-source">{citation.rating}/5 stars</span>}
    {source === "stack_exchange" && !citation.is_fixture && <p>
      {citation.author && <>{citation.author} </>}
      via Stack Exchange (<a href={license ? `https://creativecommons.org/licenses/by-sa/${license}/` : "https://stackoverflow.com/help/licensing"}
        target="_blank" rel="noreferrer">CC BY-SA</a>)
      {citation.quote !== null && " · Edited excerpt"}
    </p>}
    {showDemo && <span className="chip">Demo fixture</span>}
    {metadata?.url?.test(citation.video_url) && !showDemo && (source === "youtube" || !citation.is_fixture) &&
      <a href={citation.video_url} target="_blank" rel="noreferrer">
        {link} <span className="sr-only">for {name} (opens in a new tab)</span><ExternalLink size={13} />
      </a>}
  </div>;
}

function UsageCard({ usage }: { usage: AIUsage }) {
  const count = (value: number, row: UsageCounts) =>
    row.model_calls > 0 && row.calls_with_usage === 0 && value === 0 ? "—" : value.toLocaleString("en-IN");
  return <section className="card ai-usage" aria-labelledby="ai-usage-heading">
    <div className="report-section-heading">
      <h3 id="ai-usage-heading">AI usage</h3>
      {usage.mode === "mock" && <span className="chip">Mock</span>}
    </div>
    <dl className="usage-totals">
      <div><dt>Input tokens</dt><dd>{count(usage.input_tokens, usage)}</dd></div>
      <div><dt>Output tokens</dt><dd>{count(usage.output_tokens, usage)}</dd></div>
      <div><dt>Model calls</dt><dd>{usage.model_calls}</dd></div>
      <div><dt>Retries</dt><dd>{usage.validation_retries + usage.transport_retries}</dd></div>
      <div><dt>Run time</dt><dd>{usage.mode === "mock" ? "0 s" : `${(usage.duration_ms / 1000).toFixed(2)} s`}</dd></div>
    </dl>
    {usage.mode === "live" && <p className="muted">
      Workers AI {usage.steps.some((row) => row.provider === "workers_ai") ? "used" : "idle"}. Gemini backup {usage.gemini_used ? "used" : "idle"}. {usage.validation_retries} validation and {usage.transport_retries} transport retries.
    </p>}
    {usage.calls_with_usage < usage.model_calls && <p className="muted">
      Token counts reported for {usage.calls_with_usage} of {usage.model_calls} calls.
    </p>}
    {usage.steps.length > 0 && <div className="usage-table" role="region" aria-label="AI usage by step and model" tabIndex={0}>
      <table aria-label="Provider usage">
        <thead><tr><th scope="col">Step</th><th scope="col">Model</th><th scope="col">Input</th><th scope="col">Output</th><th scope="col">Calls</th></tr></thead>
        <tbody>{usage.steps.map((row) => <tr key={`${row.step}/${row.provider}/${row.model}`}>
          <th scope="row">{row.step.replaceAll("_", " ")}</th>
          <td>{row.model}<small className="muted">{({ groq: "Groq", workers_ai: "Workers AI", gemini: "Gemini" })[row.provider]}</small></td>
          <td>{count(row.input_tokens, row)}</td><td>{count(row.output_tokens, row)}</td><td>{row.model_calls}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </section>;
}

function BuyerSegments({ segments }: { segments: Segmentation }) {
  const groups = [
    ["City tier", segments.city_tier], ["Monthly income", segments.income_band], ["Age band", segments.age_band],
  ] as const;
  return <section className="card buyer-segments" aria-labelledby="buyer-segments-heading">
    <div className="report-section-heading"><h3 id="buyer-segments-heading">Who would buy</h3></div>
    <p className="muted">These groups contain very few simulated personas. Treat percentages as directional.</p>
    {groups.filter(([, rows]) => rows.some(({ total }) => total > 0)).map(([title, rows]) =>
      <table key={title}>
        <caption>{title}</caption>
        <thead><tr><th scope="col">Group</th><th scope="col">Before debate</th><th scope="col">After debate</th></tr></thead>
        <tbody>{rows.filter(({ total }) => total > 0).map(({ label, total, before, after }) =>
          <tr key={label}><th scope="row">{label}</th>{[before, after].map((tally, index) =>
            <td key={index}>{tally.buy_percent}% <small className="muted">{tally.buy_count} of {total}</small></td>
          )}</tr>
        )}</tbody>
      </table>
    )}
  </section>;
}

export function Report({ result, usage, comparison, fromResponseCache, onTestOffer }: {
  result: Simulation | LearnerSimulation;
  usage?: AIUsage | null;
  comparison?: OfferComparison | null;
  fromResponseCache?: boolean;
  onTestOffer?: () => void;
}) {
  if ("mode" in result) return <LearnerReport result={result} usage={usage} />;
  const { low_percent: low, high_percent: high } = result.confidence_range;
  const report = result.report;
  const delta = report ? report.after.buy_percent - report.before.buy_percent : 0;
  const demo = result.customers.some((customer) => customer.citation?.is_fixture);
  return <div className="report">
    <section className="card headline" aria-labelledby="purchase-heading">
      <div className="headline-label"><ChartNoAxesCombined size={17} /><h3 id="purchase-heading">Purchase intent</h3>
        {fromResponseCache ? <span className="chip">Report from cache</span>
          : result.evidence?.from_cache ? <span className="chip">Research from cache</span> : null}</div>
      <div className="purchase-summary">
        <div><p className="big-percent">{result.buyPercent}<span>%</span></p><p className="metric-caption">Would buy {report?.bias_flags?.length ? "after bias recheck" : report ? "after debate" : ""}</p></div>
        {report && <div className="vote-comparison">
          <div><small>Before debate</small><strong>{report.before.buy_percent}%</strong></div>
          <ArrowRight size={17} aria-hidden="true" />
          <div><small>{report.bias_flags?.length ? "After recheck" : "After debate"}</small><strong>{report.after.buy_percent}%</strong></div>
          <span className="chip shift">{delta > 0 ? <ArrowUpRight size={14} /> : delta < 0 ? <ArrowDownRight size={14} /> : null}
            {delta === 0 ? "No change" : `${delta > 0 ? "+" : ""}${delta} pp`}</span>
        </div>}
      </div>
      <div className="range">
        <div><strong>Confidence range</strong><span>{low}% – {high}%</span></div>
        <div className="range-track" aria-hidden="true">
          <span className="range-band" style={{ left: `${low}%`, width: `${high - low}%` }} />
          <span className="range-marker" style={{ left: `${result.buyPercent}%` }} />
        </div>
        <div className="range-scale" aria-hidden="true"><span>0%</span><span>50%</span><span>100%</span></div>
      </div>
      {report?.bias_flags != null && <div className="bias-recheck">
        <strong>Bias recheck</strong>
        {report.bias_flags.length ? <ul>{report.bias_flags.map(({ persona_id, blocker }) =>
          <li key={persona_id}>{result.customers[persona_id - 1]?.name ?? `Persona ${persona_id}`}: {blocker}</li>)}</ul>
          : <p>No BUY votes changed.</p>}
      </div>}
      <p className="disclaimer"><Info size={15} /> This range reflects uncertainty within the simulated panel. Real customers may respond differently.</p>
    </section>
    {comparison && report && <section className="card offer-comparison" aria-labelledby="offer-comparison-heading">
      <div className="report-section-heading"><h3 id="offer-comparison-heading">Offer comparison</h3></div>
      <table>
        <thead><tr><th scope="col">Buy rate</th><th scope="col">Original</th><th scope="col">Revised</th></tr></thead>
        <tbody>
          <tr><th scope="row">Before debate</th><td>{comparison.original_before.buy_percent}%</td><td>{report.before.buy_percent}%</td></tr>
          <tr><th scope="row">After debate</th><td>{comparison.original_after.buy_percent}%</td><td>{report.after.buy_percent}%</td></tr>
        </tbody>
      </table>
      {comparison.changes.length ? <ul className="offer-vote-changes">
        {comparison.changes.map(({ name, original, revised, original_reason, revised_reason }) =>
          <li key={name}><strong>{name} · {original} → {revised}</strong>
            <div><p><small className="muted">Original reason</small>{original_reason}</p>
              <p><small className="muted">Revised reason</small>{revised_reason}</p></div>
          </li>
        )}
      </ul> : <p className="muted">No personas changed their final vote.</p>}
    </section>}
    {report?.segmentation && <BuyerSegments segments={report.segmentation} />}
    {report && <div className="insights">
      <section className="card insight">
        <div className="insight-title"><ListFilter size={18} /><h3>Top objections</h3></div>
        {report.objections.length ? <ul className="objections">{report.objections.map(({ label, count, persona_ids }, i) =>
          <li key={i}><div><span>{label}</span>{Boolean(persona_ids?.length) && <small className="muted persona-profile">
            {persona_ids?.map((id) => result.customers[id - 1]?.name).filter(Boolean).join(", ")}
          </small>}</div><span className="chip">{count} of {result.customers.length}</span></li>)}</ul>
          : <p className="muted">The panel raised no objections.</p>}
      </section>
      <section className="card insight offer">
        <div className="insight-title"><Lightbulb size={18} /><h3>Better offer</h3></div>
        {report.better_offer.price_inr !== null && <p className="offer-price">₹{Number(report.better_offer.price_inr).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</p>}
        <p>{report.better_offer.summary}</p>
        {onTestOffer && <button type="button" className="button secondary" onClick={onTestOffer}>Test this offer</button>}
      </section>
    </div>}
    <section aria-labelledby="panel-heading">
      <div className="report-section-heading"><h3 id="panel-heading">Customer panel</h3><span className="muted">{result.customers.length} simulated customers</span></div>
      {result.evidence && <p className="evidence-scope">{evidenceLabel(result.evidence, demo)}</p>}
      <div className="customers">
        {result.customers.map(({ name, decision, reason, citation, profile }) => (
          <article key={name} className="card customer">
            <header><Avatar name={name} /><h4>{name}</h4><VoteBadge decision={decision} /></header>
            {profile && <p className="muted persona-profile">
              <span>{profile.age} · ₹{profile.income_min_inr / 1000}–{profile.income_max_inr / 1000}k/month · {profile.city_tier}</span>
              <span>{profile.work_status} · {profile.occupation}</span>
              {profile.budget_inr != null && <span>Offer budget ₹{profile.budget_inr.toLocaleString("en-IN")}</span>}
            </p>}
            {report && <small className="muted">Initial reasoning</small>}
            <p>{reason}</p>
            {citation && <CitationQuote citation={citation} name={name} />}
          </article>
        ))}
      </div>
    </section>
    {report && <section aria-labelledby="debate-heading">
      <div className="report-section-heading"><h3 id="debate-heading">Panel debate</h3><span className="muted">{report.debate.length} rounds</span></div>
      <div className="card timeline">
        {report.debate.map(({ turns }, index) => (
          <section key={index} className="round">
            <h4>Round {index + 1}</h4>
            <ol>{turns.map(({ persona_id, text, decision }) => {
              const name = result.customers[persona_id - 1]?.name ?? `Customer ${persona_id}`;
              return <li key={persona_id}><Avatar name={name} /><div className="chat-message">
                <div><strong>{name}</strong><VoteBadge decision={decision} /></div><p>{text}</p>
              </div></li>;
            })}</ol>
          </section>
        ))}
      </div>
    </section>}
    {report?.quality_check && <section className="card" aria-labelledby="quality-check-heading">
      <div className="report-section-heading"><h3 id="quality-check-heading">Quality check</h3>
        {demo && <span className="chip">Mock</span>}
      </div>
      <ul className="objections">
        {([
          ["Reasons and sources", report.quality_check.reason_support],
          ["Objections and debate", report.quality_check.objection_alignment],
          ["Better offer", report.quality_check.offer_fit],
        ] as const).map(([label, score]) =>
          <li key={label}><div>{label}<small className="muted persona-profile">{score.note}</small></div>
            <span className="chip">{score.score}/5</span></li>
        )}
      </ul>
      {report.quality_check.unsupported_persona_ids.length > 0 && <p className="muted">
        Unsupported reasons flagged for {report.quality_check.unsupported_persona_ids.map((id) =>
          result.customers[id - 1]?.name ?? `Persona ${id}`).join(", ")}.
      </p>}
    </section>}
    {usage && <UsageCard usage={usage} />}
  </div>;
}
