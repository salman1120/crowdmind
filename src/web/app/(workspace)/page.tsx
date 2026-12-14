"use client";

/** Route for the signed-in and keyless simulation workspace. */
import { ArrowRight, PanelsTopLeft, Play } from "lucide-react";
import { EmailLogin, supabase } from "../../components/auth";
import { CurrentRun } from "../../components/current-run";
import { RunHistory } from "../../components/run-history";
import { SimulationForm } from "../../components/simulation-form";
import { WorkspaceHeader } from "../../components/workspace-header";
import { useWorkspace } from "../../hooks/use-workspace";

/** Render the workspace for a signed-in user or a keyless local session. */
export default function Home() {
  const workspace = useWorkspace();
  const { authReady, canRun, localDemo, session, workspaceMode } = workspace;

  return (
    <>
      <a className="skip-link" href="#workspace">Skip to workspace</a>
      <WorkspaceHeader {...workspace} />
      <main id="workspace" tabIndex={-1}>
        <div className="page-heading">
          <div>
            <div className="breadcrumbs"><PanelsTopLeft size={15} /> Workspace <span>/</span> Simulations</div>
            <h1>{workspaceMode === "product" ? "Market simulation" : "Learner simulation"}</h1>
            <p>{workspaceMode === "product" ? "Test an idea and price with a simulated customer panel."
              : "Find what readers understand and where your explanation loses them."}</p>
          </div>
        </div>
        <div className="workspace-grid">
          <aside className="sidebar" aria-label="Run controls">
            {!authReady && <p className="card" role="status">Checking sign-in…</p>}
            {authReady && !session && (
              <a className="demo-entry" href="/demo">
                <span className="demo-entry-icon"><Play size={17} aria-hidden="true" /></span>
                <span><strong>Try the demo</strong><small>No sign-in required</small></span>
                <ArrowRight className="demo-entry-arrow" size={17} aria-hidden="true" />
              </a>
            )}
            {authReady && !session && supabase && <EmailLogin client={supabase} />}
            {authReady && !supabase && !localDemo && <p className="card" role="alert">Email sign-in is unavailable right now.</p>}
            {canRun && <>
              <SimulationForm {...workspace} />
              <RunHistory {...workspace} />
            </>}
          </aside>
          <CurrentRun {...workspace} />
        </div>
      </main>
    </>
  );
}
