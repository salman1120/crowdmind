export const learnerGoal = "Check if readers understand your writing.";

export function LearnerGuide() {
  return <div className="learner-guide">
    <strong>How it works</strong>
    <ol role="list">
      <li>Paste your text</li>
      <li>Five readers react</li>
      <li>Get a clearer sentence</li>
    </ol>
    <p>Two beginners, two intermediate readers, and one advanced reader discuss the exact sentences that lost them. The panel uses only your text.</p>
  </div>;
}
