/** Report for a learner simulation. */
import { AccuracyNotice } from "../accuracy-notice";
import { ArrowRight, ChartNoAxesCombined, Info, Lightbulb } from "lucide-react";
import type { AIUsage, LearnerSimulation, Understanding } from "../../types/reports";
import { Avatar } from "./avatar";
import { UsageCard } from "./usage-card";

const understandingLabel: Record<Understanding, string> = {
  UNDERSTOOD: "Understood", PARTIAL: "Partial", LOST: "Lost",
};

function UnderstandingBadge({ decision }: { decision: Understanding }) {
  const tone = { UNDERSTOOD: "vote-buy", PARTIAL: "shift", LOST: "vote-no" }[decision];
  return <span className={`chip ${tone}`}>{understandingLabel[decision]}</span>;
}

/** Render a learner result and its optional usage summary. */
export function LearnerReport({ result, usage }: { result: LearnerSimulation; usage?: AIUsage | null }) {
  const understood = result.learners.filter(({ after }) => after.decision === "UNDERSTOOD").length;
  const initialUnderstood = result.learners.filter(({ before }) => before.decision === "UNDERSTOOD").length;
  return <div className="report learner-report">
    <AccuracyNotice />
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
