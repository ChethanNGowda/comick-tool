"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type Row = Record<string, unknown>;

export default function HistoryPage() {
  const [items, setItems] = useState<Row[]>([]);
  const [runs, setRuns] = useState<Row[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    void Promise.all([
      apiFetch("/api/history?page=1&page_size=100").then(async response => {
        if (!response.ok) throw new Error(`Catalog history returned ${response.status}`);
        return response.json();
      }),
      apiFetch("/api/tools/runs?limit=100").then(async response => {
        if (!response.ok) throw new Error(`Workflow history returned ${response.status}`);
        return response.json();
      }),
    ]).then(([audit, workflow]) => { setItems(audit.items ?? []); setRuns(workflow.items ?? []); })
      .catch(reason => setError(reason instanceof Error ? reason.message : "History could not be loaded"))
      .finally(() => setLoading(false));
  }, []);
  return <main className="shell"><section className="page">
    <p className="eyebrow">CATALOG AND WORKFLOW AUDIT</p><h1>History</h1>
    <p className="intro">Review catalog changes and tool runs recorded by CatalogDesk.</p>
    {error && <div role="alert" className="alert-box error">{error}</div>}
    {loading ? <div className="panel muted">Loading history…</div> : <>
      <h2>Workflow runs</h2>
      {runs.length === 0 ? <div className="empty-state">No workflow runs yet. Open <Link href="/tools">Tools</Link> to start one.</div> : runs.map((run, index) => <article className="panel" key={String(run.id ?? index)}>
        <div className="step-heading"><span className="badge">{String(run.tool_id ?? run.type ?? "workflow")}</span><span className="status-label">{String(run.state ?? run.status ?? "unknown")}</span></div>
        <p className="muted">{String(run.progress && typeof run.progress === "object" ? (run.progress as Row).message ?? "" : "")}</p>
        <small>{String(run.created_at ?? "Timestamp unavailable")}</small>
        {Array.isArray(run.item_results) && <div className="item-results">{(run.item_results as Row[]).map((result, itemIndex) => <p key={itemIndex}><strong>{String(result.status ?? "")}</strong> · ComicK HID {String(result.hid ?? "")}{result.error ? ` · ${String(result.error)}` : ""}</p>)}</div>}
        {run.result !== undefined && run.result !== null && <details><summary>Read-only result</summary><pre className="json">{JSON.stringify(run.result, null, 2)}</pre></details>}
        {run.error !== undefined && run.error !== null && <p className="muted">{String((run.error as Row).message ?? "Workflow error")}</p>}
      </article>)}
      <h2>Catalog changes</h2>
      {items.length === 0 ? <div className="empty-state">No catalog changes have been recorded yet.</div> : items.map((item, index) => <article className="panel" key={String(item.id ?? index)}>
        <span className="badge">{String(item.action ?? "change")}</span><strong>{String(item.record_type ?? "")} · {String(item.record_id ?? "")}</strong>
        <p className="muted">{String(item.at ?? "")}</p><pre className="json">{JSON.stringify({ before: item.before, after: item.after }, null, 2)}</pre>
      </article>)}
    </>}
    <footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer>
  </section></main>;
}
