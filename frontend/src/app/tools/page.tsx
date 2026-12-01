"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type Tool = { id: string; name: string; description: string; category: string; required_permissions: string[];
  workflow_steps: { id: string; title: string; description: string }[]; preview_required: boolean; approval_required: boolean;
  progress_display: string; retry_behavior: string; ui_route?: string | null;
  availability: { enabled: boolean; state: string; reason?: string | null } };

export default function ToolsPage() {
  const [tools, setTools] = useState<Tool[]>([]); const [loading, setLoading] = useState(true); const [error, setError] = useState("");
  useEffect(() => { void apiFetch("/api/tools").then(async response => {
    if (!response.ok) throw new Error(`Could not load workflows (${response.status})`);
    const body = await response.json() as { items: Tool[] }; setTools(body.items);
  }).catch(reason => setError(reason instanceof Error ? reason.message : "Could not load workflows"))
    .finally(() => setLoading(false)); }, []);
  return <main className="shell"><section className="page"><p className="eyebrow">WORKFLOW TOOLBOX</p><h1>Choose a tool</h1>
    <p className="intro">Each tool guides you through checks, review and approval. Long-running work is saved in the Import Queue.</p>
    {error && <div role="alert" className="panel error">{error}</div>}
    {loading ? <div className="panel muted">Loading tools…</div> : tools.length === 0 ? <div className="empty-state">No workflow tools are registered.</div> : tools.map(tool => <article className="panel" key={tool.id}>
      <div className="step-heading"><span className="badge">{tool.category}</span><span className={`status-label ${tool.availability.enabled ? "good" : "bad"}`}>{tool.availability.state.replaceAll("_", " ")}</span></div>
      <h2>{tool.name}</h2><p className="muted">{tool.description}</p>
      <ol className="tool-steps">{tool.workflow_steps.map(step => <li key={step.id}><strong>{step.title}</strong><span className="muted">{step.description}</span></li>)}</ol>
      {tool.required_permissions.length > 0 && <p className="muted">Needs: {tool.required_permissions.join(", ")}</p>}
      <p className="muted">{tool.preview_required ? "Preview before running." : "No preview required."} {tool.approval_required ? "Owner approval required." : "Read-only; no approval needed."}</p>
      <p className="muted">Progress: {tool.progress_display}</p><p className="muted">Recovery: {tool.retry_behavior}</p>
      {tool.availability.reason && <div className="alert-box info">{tool.availability.reason}</div>}
      {tool.ui_route && <Link className={`action inline-action ${tool.availability.enabled ? "" : "disabled-link"}`} aria-disabled={!tool.availability.enabled}
        href={tool.availability.enabled ? tool.ui_route : "#"} onClick={event => { if (!tool.availability.enabled) event.preventDefault(); }}>
        {tool.availability.enabled ? "Open tool" : "Unavailable"}
      </Link>}
    </article>)}
  </section></main>;
}
