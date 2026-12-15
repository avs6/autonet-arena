// The root-cause report of a finished incident: read it here, download the Markdown, or save it as
// PDF through the browser's print dialog (the print styles leave only the report on the page).
import { useEffect, useState } from "react";
import { api } from "../store";
import { Markdown } from "../views/Docs";

export default function IncidentReport({ incidentId, version }: { incidentId: string; version: string }) {
  const [report, setReport] = useState<string | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setReport(null); setError("");
    api(`/api/incidents/${incidentId}/report`).then((r) => setReport(r.markdown)).catch((e) => setError(String(e.message ?? e)));
  }, [incidentId, version]);
  if (error) return <p className="bad">{error}</p>;
  if (!report) return <p className="muted">Writing the report…</p>;
  const file = `root-cause-${incidentId}`;
  const download = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([report], { type: "text/markdown" }));
    link.download = `${file}.md`;
    link.click();
    URL.revokeObjectURL(link.href);
  };
  const print = () => {
    const title = document.title;
    document.title = file; // browsers suggest the title as the PDF's file name
    window.addEventListener("afterprint", () => { document.title = title; }, { once: true });
    window.print();
  };
  return (
    <>
      <div className="report-actions">
        <button className="ghost" onClick={print}>Save as PDF</button>
        <button className="ghost" onClick={download}>Download Markdown</button>
      </div>
      <div className="incident-report"><Markdown text={report} /></div>
    </>
  );
}
