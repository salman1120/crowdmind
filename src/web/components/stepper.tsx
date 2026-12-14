/** Milestones and accessible status for a simulation in progress. */
import { ChartNoAxesCombined, Check, CircleAlert, MessageSquare, Search, Users, Vote } from "lucide-react";
import type { RunProgress } from "../types/runs";

export const steps = [
  { id: "research", label: "Research", completeAt: 33, icon: Search },
  { id: "personas", label: "Personas", completeAt: 66, icon: Users },
  { id: "initial_votes", label: "Reactions", completeAt: 78, icon: Vote },
  { id: "debate", label: "Debate", completeAt: 95, icon: MessageSquare },
  { id: "report", label: "Report", completeAt: 100, icon: ChartNoAxesCombined },
];

/** Show accessible progress for the supplied run step and status. */
export function Stepper({ progress, loading, failed, learners = false }: {
  progress: RunProgress | null;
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
