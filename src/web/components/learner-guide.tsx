export const learnerGoal = "Check if readers understand your writing.";

const steps = [
  { title: "Paste your text", detail: "A lesson, tutorial, or article of up to 3,000 characters." },
  { title: "Five readers react", detail: "Two beginners, two intermediate readers, and one advanced reader flag the sentences that lost them." },
  { title: "Get a clearer sentence", detail: "The most confusing sentence is rewritten. The panel uses only your text." },
] as const;

export function LearnerGuide() {
  return <div className="learner-guide">
    <strong>How it works</strong>
    <ol role="list">
      {steps.map(({ title, detail }, index) => <li key={title}>
        <span className="learner-step-number" aria-hidden="true">{index + 1}</span>
        <span><span className="learner-step-title">{title}</span><span className="learner-step-detail">{detail}</span></span>
      </li>)}
    </ol>
  </div>;
}
