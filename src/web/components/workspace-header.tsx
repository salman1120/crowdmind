/** Account controls and service status for the workspace. */
import { Activity, FlaskConical, LogOut } from "lucide-react";
import type { Workspace } from "../hooks/use-workspace";
import { PendingButton } from "./pending-button";

const serviceStatus = { checking: "Checking status", ok: "Operational", down: "Unavailable" };

type Props = Pick<Workspace, "session" | "localDemo" | "submitting" | "signingOut" | "signOut"
  | "status" | "signOutError">;

/** Render account actions and the API status indicator. */
export function WorkspaceHeader({
  session, localDemo, submitting, signingOut, signOut, status,
  signOutError,
}: Props) {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <div className="brand"><span className="brand-mark"><Activity size={22} /></span>Crowd Mind</div>
        <div className={session ? "account signed-in" : "account"}>
          {localDemo && <span className="mode-tag"><FlaskConical size={14} /> Demo mode</span>}
          {session && (
            <>
              <span className="email" title={session.user.email}>{session.user.email}</span>
              <PendingButton className="button secondary sign-out" disabled={submitting}
                pending={signingOut} onClick={() => { void signOut(); }}>
                <LogOut size={15} aria-hidden="true" />
                <span className="sign-out-label">
                  <span aria-hidden={signingOut}>Sign out</span>
                  <span aria-hidden={!signingOut}>Signing out…</span>
                </span>
              </PendingButton>
            </>
          )}
          <span className={`service-status ${status}`} tabIndex={0}>
            <span className="status-dot" aria-hidden="true" />
            <span className="sr-only" role="status">Service status, {serviceStatus[status]}</span>
            <span className="status-tooltip" aria-hidden="true">{serviceStatus[status]}</span>
          </span>
        </div>
      </div>
      <div className={signOutError ? "account-feedback has-error" : "account-feedback"} role="status">
        {signingOut ? <span className="sr-only">Signing out…</span> : signOutError ? "Couldn’t sign out. Try again." : null}
      </div>
    </header>
  );
}
