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
      const [comick, local] = await Promise.all([apiFetch("/api/comick/queue?limit=100"), apiFetch("/api/jobs?limit=100")]);
      if (!comick.ok || !local.ok) throw new Error("Could not load the saved import queue.");
      const [comickBody, localBody] = await Promise.all([comick.json(), local.json()]);
      const localItems = (localBody.items ?? []).filter((job: QueueJob) => job.type !== "comick.library_batch");
      const combined = [...(comickBody.items ?? []), ...localItems] as QueueJob[];
      combined.sort((a, b) => new Date(b.created_at ?? 0).getTime() - new Date(a.created_at ?? 0).getTime());
      setJobs(combined); setError("");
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

  async function action(job: QueueJob, name: "pause" | "resume" | "cancel" | "retry", indexes?: number[]) {
    setBusyJob(job.id); setError(""); setMessage("");
    try {
      const response = await apiFetch(`/api/comick/queue/${encodeURIComponent(job.id)}/${name}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(name === "retry" ? { indexes } : {}),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Queue action failed (${response.status})`);
      setMessage(name === "retry" ? "A new queue was created for the selected failed item." : `Queue ${name} requested.`);
      await load(true);
    } catch (reason) { setError(reason instanceof Error ? reason.message : `Could not ${name} queue`); }
    finally { setBusyJob(""); }
  }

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
    <p className="intro">ComicK changes run one title at a time. Results are saved after every item, so a restart can continue safely.</p>
    {error && <div className="alert-box error" role="alert">{error}</div>}{message && <div className="alert-box info" role="status">{message}</div>}
    <div className="stats-grid">{[["Waiting", countState("pending")], ["In progress", countState("running")], ["Paused", countState("paused")], ["Needs review", jobs.flatMap(job => job.item_results ?? []).filter(item => ["failed", "blocked", "outcome_uncertain"].includes(item.status)).length]].map(([label, value]) => <div className="stat-card" key={String(label)}><strong>{value}</strong><span>{label}</span></div>)}</div>
    <div className="workflow-actions"><Link className="action inline-action" href="/add">Add titles to ComicK</Link><button className="secondary-button" type="button" onClick={() => void load()}>Refresh queue</button></div>
    {loading ? <div className="panel muted">Loading queue…</div> : jobs.length === 0 ? <div className="empty-state">No queued work yet. <Link href="/add">Add a title to get started.</Link></div> : jobs.map(job => {
      const comickJob = job.type === "comick.library_batch";
      const resultRows = job.item_results ?? [];
      const current = job.progress?.current ?? 0;
      const total = job.progress?.total ?? resultRows.length;
      const failed = resultRows.filter(row => row.status === "failed");
      return <article className="panel" key={job.id}>
        <div className="queue-row"><div><p className="eyebrow">{comickJob ? "COMICK LIBRARY UPDATE" : job.type === "imdb.bulk_import" ? "LOCAL IMDB DATASET IMPORT" : "LOCAL CATALOG JOB"}</p><h2>{names[job.state] ?? job.state}</h2><small>Created {job.created_at ? new Date(job.created_at).toLocaleString() : "time unavailable"}</small></div><span className={`status-label ${job.state === "completed" ? "good" : job.state === "failed" ? "bad" : ""}`}>{names[job.state] ?? job.state}</span></div>
        {total > 0 && <><progress className="queue-progress" value={current} max={total}/><p className="muted">{current} of {total} · {job.progress?.message ?? "Saved progress"}</p></>}
        {!comickJob && job.error?.message && <p className="muted">{job.error.message}</p>}
        {comickJob && resultRows.length > 0 && <div className="item-results">{resultRows.map(row => <div className="queue-row" key={`${row.index}-${row.hid}`}>
          <div><strong>Item {row.index + 1}</strong><small>ComicK HID {row.hid}{row.message ? ` · ${row.message}` : row.error ? ` · ${row.error}` : ""}</small></div>
          <div className="item-actions"><span className={`status-label ${row.status === "added_successfully" ? "good" : ["failed", "blocked", "outcome_uncertain"].includes(row.status) ? "bad" : ""}`}>{names[row.status] ?? row.status}</span>
            {row.status === "failed" && <button className="link-button" disabled={busyJob === job.id} onClick={() => void action(job, "retry", [row.index])}>Retry item</button>}
          </div>
        </div>)}</div>}
        {comickJob && job.state === "running" && <button className="secondary-button" disabled={busyJob === job.id} onClick={() => void action(job, "pause")}>Pause after current title</button>}
        {comickJob && job.state === "paused" && <button className="action" disabled={busyJob === job.id} onClick={() => void action(job, "resume")}>Resume</button>}
        {comickJob && resultRows.some(row => row.status === "blocked") && <div className="alert-box info">ComicK rejected access or rate-limited this operation. Remaining titles were not submitted. Restore permission or wait for ComicK, then resume the queue.</div>}
        {comickJob && ["pending", "running", "paused"].includes(job.state) && <button className="danger-button" disabled={busyJob === job.id} onClick={() => { if (window.confirm("Cancel the remaining items in this queue? The current request will finish first.")) void action(job, "cancel"); }}>Cancel remaining</button>}
        {comickJob && failed.length > 0 && ["completed", "failed", "cancelled"].includes(job.state) && <button className="secondary-button" disabled={busyJob === job.id} onClick={() => void action(job, "retry")}>Retry failed items ({failed.length})</button>}
        {resultRows.some(row => row.status === "outcome_uncertain") && <div className="alert-box info">Some write results could not be verified. Check the title in ComicK before taking any further action; CatalogDesk will not retry uncertain writes automatically.</div>}
      </article>;
    })}
    <section className="panel"><p className="eyebrow">LOCAL IMPORTS</p><h2>Local CatalogDesk imports</h2><p className="muted">Local catalog records and ComicK library changes are separate. IMDb dataset processing, when licensed and configured, is stored only in your local SQLite catalog.</p>
      <button className="secondary-button" disabled={busyJob === "imdb"} onClick={() => void queueIMDbImport()}>{busyJob === "imdb" ? "Checking files…" : "Preview licensed local IMDb import"}</button>
    </section>
    <footer>CATALOGDESK <span>·</span> QUEUE PROGRESS IS SAVED LOCALLY</footer>
  </section></main>;
}
