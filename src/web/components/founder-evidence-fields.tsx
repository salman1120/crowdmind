"use client";

/** Founder CSV reading and column selection. */
import { useRef, useState } from "react";
import { log } from "../lib/telemetry";

export const MAX_CSV_BYTES = 1_048_576;

const sampleRows = [
  ["I would order lunch twice a week if it arrived before 1 pm.", "2026-11-24"],
  ["I can pay 120 rupees per meal, but I want to pause when I work from home.", "2026-11-25"],
  ["I would try it if the menu listed ingredients and allergens.", "2026-11-26"],
];

/** Decode the selected CSV file and return its contents and header columns. */
export async function readCsv(file: File) {
  return new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
}

function csvHeader(content: string): string[] {
  const fields: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < content.length; i++) {
    const char = content[i];
    if (char === '"') {
      if (quoted && content[i + 1] === '"') {
        field += '"';
        i++;
      } else quoted = !quoted;
    } else if (!quoted && char === ",") {
      fields.push(field);
      field = "";
    } else if (!quoted && (char === "\r" || char === "\n")) {
      break;
    } else {
      field += char;
    }
  }
  return [...fields, field];
}

/** Render the founder CSV picker and column mappings. */
export function FounderEvidenceFields() {
  const [columns, setColumns] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const fileVersion = useRef(0);

  async function selectFile(input: HTMLInputElement) {
    const version = ++fileVersion.current;
    const file = input.files?.[0];
    setColumns([]);
    setError("");
    setLoading(false);
    if (!file) return;
    if (!/\.csv$/i.test(file.name) || file.size > MAX_CSV_BYTES) {
      input.value = "";
      setError("Choose a .csv file that is 1 MB or smaller.");
      return;
    }
    setLoading(true);
    try {
      const header = csvHeader(await readCsv(file));
      if (version !== fileVersion.current) return;
      if (!header.some((value) => value.trim())) {
        log("warn", "web.evidence.file", "invalid", { code: "EVIDENCE_CSV_HEADER_MISSING" });
        input.value = "";
        setError("Choose a UTF-8 CSV with a header row.");
        return;
      }
      setColumns(header);
    } catch (error) {
      if (version !== fileVersion.current) return;
      log("warn", "web.evidence.file", "failed", { code: "EVIDENCE_FILE_READ_FAILED", error });
      input.value = "";
      setError("Choose a UTF-8 CSV with a header row.");
    } finally {
      if (version === fileVersion.current) setLoading(false);
    }
  }

  return <div className="founder-evidence-fields">
    <label>Private evidence (optional)
      <input name="founder_csv" type="file" accept=".csv,text/csv" onChange={(e) => void selectFile(e.currentTarget)}
        aria-describedby="founder-csv-help" />
    </label>
    <div className="founder-csv-help">
      <small id="founder-csv-help" className="muted">CSV, 1 MB and 500 rows max. Evidence is private to this run.</small>
      <a href="/founder-feedback-sample.csv" download>Download sample CSV</a>
    </div>
    <details className="demo-evidence founder-csv-format">
      <summary>Format</summary>
      <table>
        <caption>Example with invented customer feedback</caption>
        <thead><tr><th scope="col">Feedback</th><th scope="col">Date</th></tr></thead>
        <tbody>{sampleRows.map(([feedback, date]) =>
          <tr key={date}><td>{feedback}</td><td>{date}</td></tr>
        )}</tbody>
      </table>
      <ul>
        <li>Include a header row.</li>
        <li>After upload, choose the feedback column and an optional date column.</li>
        <li>Use YYYY-MM-DD for dates.</li>
        <li>Emails, phone numbers, and supported IDs such as PAN, Aadhaar, and UPI are removed automatically.</li>
      </ul>
    </details>
    {loading && <small role="status" className="muted">Reading columns…</small>}
    {error && <small role="alert">{error}</small>}
    {columns.length > 0 && <>
      <label>Text column
        <select name="founder_text_column" defaultValue="" required>
          <option value="" disabled>Choose a column</option>
          {columns.map((column, index) => column.trim() && <option key={index} value={index}>{column}</option>)}
        </select>
      </label>
      <label>Date column (optional)
        <select name="founder_date_column" defaultValue="">
          <option value="">No date column</option>
          {columns.map((column, index) => column.trim() && <option key={index} value={index}>{column}</option>)}
        </select>
      </label>
    </>}
  </div>;
}
