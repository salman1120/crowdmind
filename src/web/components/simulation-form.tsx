/** Product and learner forms with run allowance and final-run confirmation. */
import { AccuracyNotice } from "./accuracy-notice";
import { useState } from "react";
import { ArrowRight, ChevronDown, FlaskConical, Play } from "lucide-react";
import type { Workspace } from "../hooks/use-workspace";
import { FounderEvidenceFields } from "./founder-evidence-fields";
import { LastRunDialog, QuotaCard } from "./run-quota";

type Props = Pick<Workspace, "workspaceMode" | "setWorkspaceMode" | "allowance" | "session" | "submitIdea"
  | "submitting" | "loading" | "productRunButton" | "canSubmit" | "signingOut"
  | "simulationPending" | "simulationLabel" | "submitLesson" | "pendingIdea" | "setPendingIdea"
  | "startIdea">;

/** Render the product and learner forms with the shared allowance. */
export function SimulationForm({
  workspaceMode, setWorkspaceMode, allowance, session, submitIdea, submitting,
  loading, productRunButton, canSubmit, signingOut, simulationPending, simulationLabel,
  submitLesson, pendingIdea, setPendingIdea, startIdea,
}: Props) {
  const [market, setMarket] = useState("India");
  return (
    <section className="card form-card" aria-labelledby="new-run-heading">
      <div className="section-heading"><span className="icon-tile"><FlaskConical size={19} /></span>
        <div><h2 id="new-run-heading">New simulation</h2>
          <p>{workspaceMode === "product" ? "Define the offer your panel will evaluate."
            : "Choose a topic level and paste your tutorial or article."}</p></div>
      </div>
      <div className="workspace-modes" role="group" aria-label="Simulation mode">
        <button type="button" className="button"
          aria-pressed={workspaceMode === "product"} onClick={() => setWorkspaceMode("product")}>Product</button>
        <button type="button" className="button"
          aria-pressed={workspaceMode === "learners"} onClick={() => setWorkspaceMode("learners")}>Learners</button>
      </div>
      <QuotaCard {...allowance} />
      <form hidden={workspaceMode !== "product"} key={`product-${session?.user.id ?? "demo"}`} onSubmit={submitIdea} aria-busy={submitting}>
        <fieldset disabled={loading}>
          <label>Idea name<input name="name" placeholder="Lunchbox Club" required maxLength={500} /></label>
          <label>Description<textarea name="description" placeholder="A weekday lunch subscription for office teams"
            required maxLength={500} rows={3} /></label>
          <label>Target customer<input name="target_customer" placeholder="Office workers in Pune" required maxLength={500} /></label>
          <label>Launch market
            <span className="learner-level-field">
              <select name="market" value={market} onChange={(event) => setMarket(event.target.value)}>
                <option>India</option>
                <option>United States</option>
              </select>
              <ChevronDown size={17} aria-hidden="true" />
            </span>
          </label>
          {market === "United States" && <label>Original price (USD)
            <input name="price_usd" inputMode="decimal" required />
          </label>}
          <label>{market === "United States" ? "Price (INR equivalent)" : "Price (INR)"}<span className="price-field"><span aria-hidden="true">₹</span>
            <input name="price_inr" inputMode="decimal" placeholder="1799.00" required /></span></label>
          <label><span>Category <span className="muted">(optional)</span></span>
            <input name="category" placeholder="Auto-detect from your idea" maxLength={500} /></label>
          {session && <FounderEvidenceFields />}
          <AccuracyNotice />
          <button ref={productRunButton} className="button primary run-button" type="submit" disabled={!canSubmit || signingOut}
            data-pending={simulationPending} aria-describedby="run-allowance">
            <Play size={16} />{simulationLabel}<ArrowRight size={17} />
          </button>
          {!canSubmit && (allowance.quota || allowance.unavailable) &&
            <button type="submit" className="button secondary" disabled={signingOut}>
              Check for saved report
            </button>}
        </fieldset>
      </form>
      <form className="learner-form" hidden={workspaceMode !== "learners"} key={`learners-${session?.user.id ?? "demo"}`}
        onSubmit={submitLesson} aria-busy={submitting}>
        <fieldset disabled={loading}>
          <label><span>Tutorial or article <span className="muted">(up to 3,000 characters)</span></span>
            <textarea name="article" rows={7} maxLength={3000} required /></label>
          <label>Topic level
            <span className="learner-level-field">
              <select name="level" defaultValue="beginner">
                <option value="beginner">Beginner</option>
                <option value="intermediate">Intermediate</option>
                <option value="advanced">Advanced</option>
              </select>
              <ChevronDown size={17} aria-hidden="true" />
            </span>
          </label>
          <AccuracyNotice />
          <button className="button primary run-button" type="submit" disabled={!canSubmit || signingOut}
            data-pending={simulationPending} aria-describedby="run-allowance">
            <Play size={16} />{simulationPending ? simulationLabel : "Run learner panel"}<ArrowRight size={17} />
          </button>
        </fieldset>
      </form>
      <LastRunDialog open={pendingIdea !== null && canSubmit && allowance.quota?.remaining === 1}
        seconds={allowance.seconds} onClose={() => {
          const restore = pendingIdea && "idea" in pendingIdea;
          setPendingIdea(null);
          if (restore) requestAnimationFrame(() => productRunButton.current?.focus());
        }}
        onConfirm={() => {
          if (pendingIdea) void startIdea(pendingIdea);
          setPendingIdea(null);
        }} />
    </section>
  );
}
