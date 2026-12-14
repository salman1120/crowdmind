import { Download, ExternalLink, Link2 } from "lucide-react";
import { useState } from "react";
import exportsByReport from "../data/demo-exports.json";
import sourcesByTopic from "../data/demo-sources.json";

type Topic = keyof typeof sourcesByTopic;
type Format = "pdf" | "csv";
const exports = exportsByReport as Partial<Record<string, Record<Format, string>>>;

/** Show the verified public reading used to contextualize the recorded scenario. */
export function DemoSources({ topic }: { topic: Topic }) {
  return <section className="card demo-sources" aria-labelledby="demo-source-heading">
    <h3 id="demo-source-heading">Source context</h3>
    <p className="muted">Public references for this scenario. Panel reactions and sample CSV responses are simulated.</p>
    <ul>{sourcesByTopic[topic].map(({ title, url, detail }) => <li key={url}>
      <a href={url} target="_blank" rel="noopener noreferrer">{title} <ExternalLink size={14} aria-hidden="true" /></a>
      <p>{detail}</p>
    </li>)}</ul>
  </section>;
}

/** Download bundled exports and share a read-only link to a public example. */
export function DemoReportTools({ reportKey }: { reportKey: string }) {
  const [shareUrl, setShareUrl] = useState("");
  const [copied, setCopied] = useState(false);
  const files = exports[reportKey];
  if (!files) return null;

  function download(format: Format, encoded: string) {
    const bytes = Uint8Array.from(atob(encoded), (character) => character.charCodeAt(0));
    const blob = new Blob([bytes], { type: format === "pdf" ? "application/pdf" : "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `crowd-mind-demo-${reportKey}.${format}`;
    anchor.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function share() {
    const url = new URL("/demo", location.origin);
    url.searchParams.set("report", reportKey);
    setShareUrl(url.href);
    try {
      await navigator.clipboard.writeText(url.href);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return <div className="demo-report-tools">
    <div className="report-exports" role="group" aria-label="Report downloads">
      {(["pdf", "csv"] as const).map((format) => <button className="button secondary" type="button" key={format}
        onClick={() => download(format, files[format])}>
        <Download size={16} aria-hidden="true" /> Download {format.toUpperCase()}
      </button>)}
      <button className="button secondary" type="button" onClick={() => void share()}>
        <Link2 size={16} aria-hidden="true" /> Share report
      </button>
    </div>
    {shareUrl && <label className="demo-share-link">Public demo link
      <input value={shareUrl} readOnly onFocus={(event) => event.target.select()} />
      <span className="muted" role="status">{copied ? "Link copied." : "Select the link to copy it."}</span>
    </label>}
  </div>;
}
