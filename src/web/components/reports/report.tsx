/** Dispatch a simulation result to the product or learner report. */
import { AccuracyNotice } from "../accuracy-notice";
import { ArrowDownRight, ArrowRight, ArrowUpRight, ChartNoAxesCombined, Info, Lightbulb, ListFilter } from "lucide-react";
import type { AIUsage, Decision, LearnerSimulation, OfferComparison, Segmentation, Simulation } from "../../types/reports";
import { LearnerReport } from "./learner-report";
import { CitationQuote } from "./citation-quote";
import { Avatar } from "./avatar";
import { UsageCard } from "./usage-card";

function evidenceLabel(evidence: NonNullable<Simulation["evidence"]>, demo: boolean): string {
  if (demo) return `${evidence.comment_count} comments from the demo evidence for “${evidence.search_phrase}”.`;
  const cityScope = evidence.city
    ? ` · ${evidence.city_mentions} of ${evidence.comment_count} comments mention ${evidence.city}` +
      (evidence.city_mentions === 0 ? ". Use these excerpts as category feedback." : "")
    : "";
  const hasEarlierSource = evidence.has_play_store || evidence.has_dataset;
  if (hasEarlierSource || evidence.has_hacker_news || evidence.has_app_store || evidence.has_stack_exchange || evidence.has_bluesky || evidence.has_mastodon || evidence.has_founder_evidence) {
    const sources = [evidence.video_count ? "YouTube" : null, evidence.has_hacker_news ? "Hacker News" : null,
      evidence.has_app_store ? "App Store" : null,
      evidence.has_stack_exchange ? "Stack Exchange" : null,
      evidence.has_bluesky ? "Bluesky" : null, evidence.has_mastodon ? "Mastodon" : null,
      hasEarlierSource ? "earlier sources" : null, evidence.has_founder_evidence ? "your data" : null].filter(Boolean).join(" + ");
    return `${evidence.comment_count} comments from ${sources} · “${evidence.search_phrase}”${cityScope}`;
  }
  const base = `${evidence.comment_count} comments from ${evidence.video_count} YouTube videos · “${evidence.search_phrase}”`;
  if (!evidence.city) return base;
  const searchScope = evidence.city_search_used ? `Search focused on ${evidence.city}` : "India-wide search after a thin local match";
  return `${base} · ${searchScope}${cityScope}`;
}

function VoteBadge({ decision }: { decision: Decision }) {
  return <span className={`chip vote-${decision.toLowerCase()}`}>{decision}</span>;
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

/** Render the supplied product or learner result with optional owner controls. */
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
  const offer = report?.better_offer;
  const offerPrice = offer?.price_usd ?? offer?.price_inr;
  const offerCurrency = offer?.price_usd != null ? "USD" : "INR";
  const delta = report ? report.after.buy_percent - report.before.buy_percent : 0;
  const demo = result.customers.some((customer) => customer.citation?.is_fixture);
  return <div className="report">
    <AccuracyNotice />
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
      {result.launch_outlook && <div className="range">
        <div><strong>Launch outlook</strong><span>{result.launch_outlook.percent}%</span></div>
        <p className="muted">{result.launch_outlook.reason}</p>
      </div>}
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
        {offerPrice != null && <p className="offer-price">
          {Number(offerPrice).toLocaleString(offerCurrency === "USD" ? "en-US" : "en-IN", {
            style: "currency", currency: offerCurrency,
          })}
        </p>}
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
              {profile.income_min_usd != null && profile.income_max_usd != null ? <span>
                {profile.age} · ${profile.income_min_usd.toLocaleString("en-US")}–${profile.income_max_usd.toLocaleString("en-US")}/month
              </span> : <span>{profile.age} · ₹{profile.income_min_inr / 1000}–{profile.income_max_inr / 1000}k/month · {profile.city_tier}</span>}
              <span>{profile.work_status} · {profile.occupation}</span>
              {profile.budget_usd != null ? <span>Monthly offer budget ${profile.budget_usd.toLocaleString("en-US")}</span>
                : profile.income_min_usd == null && profile.budget_inr != null && <span>Offer budget ₹{profile.budget_inr.toLocaleString("en-IN")}</span>}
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
