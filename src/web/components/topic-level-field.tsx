import type { LearnerLevel } from "../types/reports";
import { FormDropdown } from "./form-dropdown";

const levels = [
  { value: "beginner", label: "Beginner" },
  { value: "intermediate", label: "Intermediate" },
  { value: "advanced", label: "Advanced" },
] as const;

export function TopicLevelField({ value, onChange, describedBy }: {
  value: LearnerLevel;
  onChange: (value: LearnerLevel) => void;
  describedBy: string;
}) {
  return <FormDropdown label="Topic level" name="level" choices={levels} value={value}
    onChange={onChange} describedBy={describedBy} />;
}
