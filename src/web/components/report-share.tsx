"use client";

/** Owner controls for creating and revoking share links. */
import { log } from "../lib/telemetry";
import { ResponseFailure } from "../lib/failure-details";
import { useEffect, useRef, useState } from "react";

/** Render sharing controls for the signed-in owner's run. */
export function ReportShare({ api, runId, accessToken }: { api: string; runId: string; accessToken?: string }) {
  const [link, setLink] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), [runId, accessToken]);

  async function updateShare(method: "POST" | "DELETE") {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setMessage("");
    try {
      const response = await fetch(`${api}/runs/${encodeURIComponent(runId)}/share`, {
        method, cache: "no-store", signal: controller.signal,
        headers: accessToken ? { Authorization: `Bearer ${accessToken}` } : {},
      });
      if (!response.ok) throw new ResponseFailure(response.status);
      if (method === "POST") {
        const { token }: { token: string } = await response.json();
        if (!controller.signal.aborted) {
          setLink(`${location.origin}/share#${token}`);
          setMessage("Link created. It expires in seven days.");
        }
      } else if (!controller.signal.aborted) {
        setLink("");
        setMessage("Share link revoked.");
      }
    } catch (error) {
      if (!controller.signal.aborted) log("warn", method === "POST" ? "web.share.create" : "web.share.revoke", "failed", { code: "SHARE_UPDATE_FAILED", error });
      if (!controller.signal.aborted) setMessage("Could not update the share link.");
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <section className="card" aria-labelledby="report-share-heading">
    <div className="report-section-heading"><h3 id="report-share-heading">Share report</h3></div>
    <div className="usage-totals">
      <button type="button" className="button secondary" disabled={pending}
        onClick={() => void updateShare("POST")}>Create link</button>
      <button type="button" className="button secondary" disabled={pending}
        onClick={() => void updateShare("DELETE")}>Revoke link</button>
    </div>
    {link && <label>Read-only share link<input type="text" value={link} readOnly onFocus={(event) => event.target.select()} /></label>}
    {message && <p role="status">{message}</p>}
  </section>;
}
