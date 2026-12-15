import { Check, ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

type DropdownProps<Value extends string> = {
  label: string;
  describedBy?: string;
  name: string;
  choices: readonly { value: Value; label: string }[];
  value: Value;
  onChange: (value: Value) => void;
};

/** Use the same radio dropdown and keyboard behavior for short form option lists. */
export function FormDropdown<Value extends string>({
  label, name, choices, value, onChange, describedBy,
}: DropdownProps<Value>) {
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
    <span id={labelId} className="topic-level-label">{label}</span>
    <button className="topic-level-trigger" type="button" ref={trigger} aria-expanded={open}
      aria-labelledby={`${labelId} ${valueId}`} aria-describedby={describedBy} aria-controls={optionsId}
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
      <span id={valueId}>{choices.find((option) => option.value === value)?.label}</span>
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
      {choices.map(({ value: optionValue, label }) =>
        <label className="topic-level-option" key={optionValue}
          onMouseDown={(event) => event.preventDefault()}
          onClick={(event) => {
            if (event.detail > 0) {
              onChange(optionValue);
              close();
            }
          }}>
          <input type="radio" name={name} value={optionValue} checked={value === optionValue}
            onChange={() => onChange(optionValue)} />
          {label}
          {value === optionValue && <Check size={17} aria-hidden="true" />}
        </label>
      )}
    </div>
  </div>;
}
