"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type ItemResult = { index: number; hid: string; status: string; message?: string; error?: string; retry_after?: string };
type QueueJob = {
  id: string; type: string; state: string; created_at?: string; updated_at?: string;
  progress?: { current?: number; total?: number | null; message?: string };
  item_results?: ItemResult[]; result?: { summary?: Record<string, number> }; error?: { message?: string };
};

const names: Record<string, string> = {
  pending: "Waiting", running: "In progress", paused: "Paused", completed: "Finished", failed: "Failed", cancelled: "Cancelled",
  processing: "Processing", added_successfully: "Added successfully", already_exists: "Already in your library", blocked: "Paused by ComicK access or rate limit",
  removed_successfully: "Unfollowed and verified", already_absent: "Already unfollowed",
  skipped: "Skipped", needs_manual_review: "Needs your review", outcome_uncertain: "Result not confirmed",
};

export default function ImportQueuePage() {
  const [jobs, setJobs] = useState<QueueJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busyJob, setBusyJob] = useState("");

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const local = await apiFetch("/api/jobs?limit=100");
      if (!local.ok) throw new Error("Could not load the local import queue.");
      const localBody = await local.json();
      const localItems = (localBody.items ?? []).filter((job: QueueJob) => job.type !== "comick.library_batch") as QueueJob[];
      localItems.sort((a, b) => new Date(b.created_at ?? 0).getTime() - new Date(a.created_at ?? 0).getTime());
      setJobs(localItems); setError("");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Queue is unavailable"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    const active = jobs.some(job => ["pending", "running"].includes(job.state));
    if (!active) return;
    const timer = window.setInterval(() => void load(true), 2000);
    return () => window.clearInterval(timer);
  }, [jobs, load]);

  async function queueIMDbImport() {
    setError(""); setMessage(""); setBusyJob("imdb");
    try {
      const previewResponse = await apiFetch("/api/tools/imdb.bulk_import/preview", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ inputs: {} }) });
      const preview = await previewResponse.json();
      if (!previewResponse.ok) throw new Error(preview.detail ?? `IMDb preflight failed (${previewResponse.status})`);
      const files = (preview.files as string[]).join(", ");
      if (!window.confirm(`Review the local IMDb import.\n\nFiles: ${files}\nRatings included: ${preview.ratings_enabled ? "yes" : "no"}\n\nThis streams source observations into your private CatalogDesk database. Continue?`)) return;
      const runResponse = await apiFetch("/api/tools/imdb.bulk_import/run", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ preview_id: preview.preview_id, approved: true }) });
      const body = await runResponse.json();
      if (!runResponse.ok) throw new Error(body.detail ?? `IMDb import could not be queued (${runResponse.status})`);
      setMessage(`Local IMDb import queued: ${body.job.id}`); await load(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "IMDb import is unavailable"); }
    finally { setBusyJob(""); }
  }

  const countState = (state: string) => jobs.filter(job => job.state === state).length;
  return <main className="shell"><section className="page">
    <p className="eyebrow">SAVED LOCAL WORK</p><h1>Import Queue</h1>
    <p className="intro">Track local metadata imports and processing jobs. Provider discovery and import previews start in Discovery; ComicK personal-library operations are kept outside this core workflow.</p>
    {error && <div className="alert-box error" role="alert">{error}</div>}{message && <div className="alert-box info" role="status">{message}</div>}
    <div className="stats-grid">{[["Waiting", countState("pending")], ["In progress", countState("running")], ["Failed", countState("failed")], ["Completed", countState("completed")]].map(([label, value]) => <div className="stat-card" key={String(label)}><strong>{value}</strong><span>{label}</span></div>)}</div>
    <div className="workflow-actions"><Link className="action inline-action" href="/search">Discover metadata</Link><button className="secondary-button" type="button" onClick={() => void load()}>Refresh queue</button></div>
    <section className="panel"><p className="eyebrow">LOCAL IMPORTS</p><h2>Local CatalogDesk imports</h2><p className="muted">Provider metadata is saved to this private SQLite catalog. IMDb dataset processing is available only when its personal-use licensing gate and local files are configured.</p>
      <button className="secondary-button" disabled={busyJob === "imdb"} onClick={() => void queueIMDbImport()}>{busyJob === "imdb" ? "Checking files…" : "Preview licensed local IMDb import"}</button>
    </section>
    {loading ? <div className="panel muted">Loading queue…</div> : jobs.length === 0 ? <div className="empty-state">No queued local work yet. <Link href="/search">Discover a title to get started.</Link></div> : jobs.map(job => {
      const current = job.progress?.current ?? 0;
      const total = job.progress?.total ?? 0;
      return <article className="panel" key={job.id}>
        <div className="queue-row"><div><p className="eyebrow">{job.type === "imdb.bulk_import" ? "LOCAL IMDB DATASET IMPORT" : "LOCAL CATALOG JOB"}</p><h2>{names[job.state] ?? job.state}</h2><small>Created {job.created_at ? new Date(job.created_at).toLocaleString() : "time unavailable"}</small></div><span className={`status-label ${job.state === "completed" ? "good" : job.state === "failed" ? "bad" : ""}`}>{names[job.state] ?? job.state}</span></div>
        {total > 0 && <><progress className="queue-progress" value={current} max={total}/><p className="muted">{current} of {total} · {job.progress?.message ?? "Saved progress"}</p></>}
        {job.error?.message && <p className="muted">{job.error.message}</p>}
        {job.state === "running" && <button className="secondary-button" disabled={busyJob === job.id} onClick={async () => {
          setBusyJob(job.id); setError("");
          try { const response = await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/cancel`, { method: "POST" }); const body = await response.json(); if (!response.ok) throw new Error(body.detail ?? `API returned ${response.status}`); setMessage("Cancellation requested."); await load(true); }
          catch (reason) { setError(reason instanceof Error ? reason.message : "Could not cancel job"); }
          finally { setBusyJob(""); }
        }}>Cancel job</button>}
      </article>;
    })}
    <footer>CATALOGDESK <span>·</span> QUEUE PROGRESS IS SAVED LOCALLY</footer>
  </section></main>;
}
