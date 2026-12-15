import { useId, useRef, useState } from "react";
import type { LearnerLevel } from "../types/reports";
import { LearnerGuide } from "./learner-guide";
import { TopicLevelField } from "./topic-level-field";

const example = "An emergency fund is money you set aside for unexpected costs, such as a broken phone or a medical bill. Start by saving a small amount each week. Keep the balance liquid so a sudden expense does not force you to borrow.";

export function LearnerFields() {
  const [article, setArticle] = useState("");
  const [level, setLevel] = useState<LearnerLevel>("beginner");
  const articleId = useId();
  const levelHintId = useId();
  const countId = useId();
  const textarea = useRef<HTMLTextAreaElement>(null);

  return <>
    <LearnerGuide />
    <div className="learner-text-field">
      <div className="learner-text-heading">
        <label htmlFor={articleId}>Tutorial or article</label>
        <button type="button" className="button secondary learner-example" disabled={article.trim().length > 0}
          onClick={() => {
            setArticle(example);
            setLevel("beginner");
            textarea.current?.focus();
          }}>Try an example</button>
      </div>
      <textarea id={articleId} ref={textarea} name="article" rows={7} maxLength={3000} required
        placeholder="Paste the lesson or article you want readers to review."
        aria-describedby={countId} value={article} onChange={(event) => setArticle(event.target.value)} />
      <p id={countId} className="learner-field-hint learner-char-count">{article.length.toLocaleString("en-IN")} / 3,000 characters</p>
    </div>
    <div className="learner-text-field">
      <TopicLevelField value={level} onChange={setLevel} describedBy={levelHintId} />
      <p id={levelHintId} className="learner-field-hint">Choose the level of the reader you’re writing for.</p>
    </div>
  </>;
}
