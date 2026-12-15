/** Topic level selector for the learner form. */
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import type { LearnerLevel } from "../types/reports";

const levels = [
  { value: "beginner", label: "Beginner" },
  { value: "intermediate", label: "Intermediate" },
  { value: "advanced", label: "Advanced" },
] as const;

/** Show the current level and submit the selected radio value with the form. */
export function TopicLevelField() {
  const [level, setLevel] = useState<LearnerLevel>("beginner");
  const [open, setOpen] = useState(false);
  const labelId = useId();
  const valueId = useId();
  const optionsId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const options = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (open) options.current?.querySelector<HTMLInputElement>("input:checked")?.focus();
  }, [open]);

  function close() {
    setOpen(false);
    trigger.current?.focus();
  }

  return <div className="topic-level" onBlur={(event) => {
    if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
  }}>
    <span id={labelId} className="topic-level-label">Topic level</span>
    <button className="topic-level-trigger" type="button" ref={trigger} aria-expanded={open}
      aria-labelledby={`${labelId} ${valueId}`} aria-controls={optionsId}
      onClick={() => setOpen(!open)}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          setOpen(true);
        }
        if (event.key === "Escape" && open) {
          event.preventDefault();
          close();
        }
      }}>
      <span id={valueId}>{levels.find((option) => option.value === level)?.label}</span>
      <ChevronDown size={17} aria-hidden="true" />
    </button>
    <div id={optionsId} ref={options} hidden={!open} className="topic-level-options"
      role="radiogroup" aria-labelledby={labelId}
      onKeyDown={(event) => {
        if (event.key === "Escape" || event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          close();
        }
      }}>
      {levels.map(({ value, label }) =>
        <label className="topic-level-option" key={value}
          onMouseDown={(event) => event.preventDefault()}
          onClick={(event) => {
            if (event.detail > 0) {
              setLevel(value);
              close();
            }
          }}>
          <input type="radio" name="level" value={value} checked={level === value}
            onChange={() => setLevel(value)} />
          {label}
          {level === value && <Check size={17} aria-hidden="true" />}
        </label>
      )}
    </div>
  </div>;
}
