import { ArrowDownRight, ArrowRight, ArrowUpRight, ChartNoAxesCombined, Check, CircleAlert, ExternalLink, Info, Lightbulb, ListFilter, MessageSquare, Search, Users, Vote } from "lucide-react";

type Decision = "BUY" | "NO";

export type Simulation = {
  buyPercent: number;
  confidence_range: { low_percent: number; high_percent: number };
  customers: {
    name: string;
    decision: Decision;
    reason: string;
    citation?: { quote: string | null; video_url: string; is_fixture: boolean } | null;
  }[];
  evidence?: {
    search_phrase: string;
    city: string | null;
    city_search_used: boolean;
    video_count: number;
    comment_count: number;
    city_mentions: number;
  } | null;
  report?: {
    before: { buy_percent: number };
    after: { buy_percent: number };
    objections: { label: string; count: number }[];
    better_offer: { summary: string; price_inr: string | null };
    debate: { turns: { persona_id: number; text: string; decision: Decision }[] }[];
  } | null;
};

export const steps = [
  { id: "research", label: "Research", completeAt: 33, icon: Search },
  { id: "personas", label: "Personas", completeAt: 66, icon: Users },
  { id: "initial_votes", label: "Reactions", completeAt: 78, icon: Vote },
  { id: "debate", label: "Debate", completeAt: 95, icon: MessageSquare },
  { id: "report", label: "Report", completeAt: 100, icon: ChartNoAxesCombined },
];

export function Stepper({ progress, loading, failed }: {
  progress: { progress: number; current_step: string | null } | null;
  loading: boolean;
  failed: boolean;
}) {
  return <ol className="card stepper" aria-label="Simulation progress">
    {steps.map(({ id, label, completeAt, icon: Icon }) => {
      const complete = (progress?.progress ?? 0) >= completeAt;
      const current = !complete && progress?.current_step === id;
      const state = complete ? "complete" : current && failed ? "failed" : current && loading ? "active" : "pending";
      return <li key={id} className={`step ${state}`} aria-current={current ? "step" : undefined}>
        <span className="step-icon" aria-hidden="true">{complete ? <Check size={17} /> : state === "failed" ? <CircleAlert size={17} /> : <Icon size={17} />}</span>
        <span>{label}<span className="sr-only">, {state === "active" ? "in progress" : state}</span></span>
      </li>;
    })}
  </ol>;
}

function evidenceLabel(evidence: NonNullable<Simulation["evidence"]>, demo: boolean): string {
  if (demo) return `${evidence.comment_count} comments from the demo evidence for “${evidence.search_phrase}”.`;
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

export function Report({ result }: { result: Simulation }) {
  const { low_percent: low, high_percent: high } = result.confidence_range;
  const report = result.report;
  const delta = report ? report.after.buy_percent - report.before.buy_percent : 0;
  const demo = result.customers.some((customer) => customer.citation?.is_fixture);
  return <div className="report">
    <section className="card headline" aria-labelledby="purchase-heading">
      <div className="headline-label"><ChartNoAxesCombined size={17} /><h3 id="purchase-heading">Purchase intent</h3></div>
      <div className="purchase-summary">
        <div><p className="big-percent">{result.buyPercent}<span>%</span></p><p className="metric-caption">Would buy {report ? "after debate" : ""}</p></div>
        {report && <div className="vote-comparison">
          <div><small>Before debate</small><strong>{report.before.buy_percent}%</strong></div>
          <ArrowRight size={17} aria-hidden="true" />
          <div><small>After debate</small><strong>{report.after.buy_percent}%</strong></div>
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
      <p className="disclaimer"><Info size={15} /> This range reflects uncertainty within the simulated panel. Real customers may respond differently.</p>
    </section>
    {report && <div className="insights">
      <section className="card insight">
        <div className="insight-title"><ListFilter size={18} /><h3>Top objections</h3></div>
        {report.objections.length ? <ul className="objections">{report.objections.map(({ label, count }) =>
          <li key={label}><span>{label}</span><span className="chip">{count} of {result.customers.length}</span></li>)}</ul>
          : <p className="muted">The panel raised no objections.</p>}
      </section>
      <section className="card insight offer">
        <div className="insight-title"><Lightbulb size={18} /><h3>Better offer</h3></div>
        {report.better_offer.price_inr !== null && <p className="offer-price">₹{Number(report.better_offer.price_inr).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</p>}
        <p>{report.better_offer.summary}</p>
      </section>
    </div>}
    <section aria-labelledby="panel-heading">
      <div className="report-section-heading"><h3 id="panel-heading">Customer panel</h3><span className="muted">{result.customers.length} simulated customers</span></div>
      {result.evidence && <p className="evidence-scope">{evidenceLabel(result.evidence, demo)}</p>}
      <div className="customers">
        {result.customers.map(({ name, decision, reason, citation }) => (
          <article key={name} className="card customer">
            <header><Avatar name={name} /><h4>{name}</h4><VoteBadge decision={decision} /></header>
            {report && <small className="muted">Initial reasoning</small>}
            <p>{reason}</p>
            {citation && <div className="quote">
              {citation.quote !== null && <blockquote>{citation.quote}</blockquote>}
              {citation.is_fixture && citation.quote !== null ? <span className="chip">Demo fixture</span> :
                /^https:\/\/www\.youtube\.com\/watch\?v=[A-Za-z0-9_-]{11}$/.test(citation.video_url) &&
                  <a href={citation.video_url} target="_blank" rel="noreferrer">{citation.quote === null ? "View on YouTube" : "Source video"} <span className="sr-only">for {name} (opens in a new tab)</span><ExternalLink size={13} /></a>}
            </div>}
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
  </div>;
}
