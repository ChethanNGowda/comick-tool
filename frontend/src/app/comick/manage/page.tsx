"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../../lib/api";

type LibraryTitle = { hid: string; title?: string; name?: string; status?: number; media_type?: string; progress?: unknown; rating?: number };
type Operation = "unfollow" | "status";

function label(row: LibraryTitle) { return row.title ?? row.name ?? row.hid; }

export default function ComicKManagePage() {
  const [rows, setRows] = useState<LibraryTitle[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [operation, setOperation] = useState<Operation>("status");
  const [status, setStatus] = useState(1);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const response = await apiFetch("/api/comick/library?limit=100");
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `ComicK library could not be loaded (${response.status})`);
      setRows(body.items ?? []);
      setSelected(current => current.filter(hid => (body.items ?? []).some((row: LibraryTitle) => row.hid === hid)));
    } catch (reason) { setError(reason instanceof Error ? reason.message : "ComicK library is unavailable"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function previewAndQueue() {
    if (!selected.length) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const items = selected.map(hid => operation === "unfollow"
        ? { hid, operation: "unfollow", values: {} }
        : { hid, operation: "update", values: { status } });
      const previewResponse = await apiFetch("/api/tools/comick.library_mass_management/preview", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ inputs: { items } }),
      });
      const preview = await previewResponse.json();
      if (!previewResponse.ok) throw new Error(preview.detail ?? `ComicK preview failed (${previewResponse.status})`);
      const willChange = (preview.plan ?? []).filter((item: { status: string }) => ["will_unfollow", "will_update"].includes(item.status));
      const summary = (preview.plan ?? []).map((item: { title?: string; hid: string; status: string }) => `• ${item.title ?? item.hid}: ${item.status.replaceAll("_", " ")}`).join("\n");
      const warning = operation === "unfollow"
        ? "ComicK will remove these titles from your followed library. This may also remove saved library notes, ratings, or custom-list membership as described by ComicK."
        : "This changes the reading/watching status in your ComicK library.";
      if (!willChange.length) { setMessage("Preview found no remote changes to queue."); return; }
      if (!window.confirm(`${warning}\n\n${summary}\n\nQueue these ${willChange.length} approved operation(s)?`)) return;
      const runResponse = await apiFetch("/api/tools/comick.library_mass_management/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preview_id: preview.preview_id, approved: true }),
      });
      const result = await runResponse.json();
      if (!runResponse.ok) throw new Error(result.detail ?? `ComicK operations were not queued (${runResponse.status})`);
      setMessage(`Approved batch queued. Track per-title verification in Import Queue (job ${result.job.id}).`);
      setSelected([]);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "ComicK operation could not be queued"); }
    finally { setBusy(false); }
  }

  return <main className="shell"><section className="page">
    <p className="eyebrow">DIRECT COMICK ACCOUNT</p><h1>ComicK library manager</h1>
    <p className="intro">Manage your followed titles on ComicK. These actions change your remote library; they do not delete manga, chapters, anime, or episodes from ComicK’s catalog.</p>
    {error && <div role="alert" className="alert-box error">{error}</div>}{message && <div role="status" className="alert-box info">{message}</div>}
    <div className="workflow-actions"><button className="secondary-button" onClick={() => void load()} disabled={loading || busy}>Refresh ComicK library</button><Link className="action inline-action" href="/imports">View operation history</Link></div>
    <section className="panel"><h2>Bulk operation</h2><label className="field-label">Operation<select value={operation} onChange={event => setOperation(event.target.value as Operation)}><option value="status">Update reading/watching status</option><option value="unfollow">Unfollow selected titles</option></select></label>
      {operation === "status" && <label className="field-label">New status<select value={status} onChange={event => setStatus(Number(event.target.value))}><option value={1}>Reading / Watching</option><option value={2}>Completed</option><option value={3}>On hold</option><option value={4}>Dropped</option><option value={5}>Plan to read / watch</option></select></label>}
      {operation === "unfollow" && <div className="alert-box info">Each unfollow is checked before submission and read again afterward. Uncertain results are never retried automatically.</div>}
      <button className={operation === "unfollow" ? "danger-button" : "action"} disabled={busy || !selected.length} onClick={() => void previewAndQueue()}>{busy ? "Checking and queueing…" : `Preview ${selected.length} selected`}</button>
    </section>
    {loading ? <div className="panel muted">Loading your ComicK library…</div> : rows.length === 0 ? <div className="empty-state">No followed titles were returned. Check that ComicK is connected with library:read access.</div> : <section className="panel"><div className="step-heading"><h2>Followed titles</h2><button className="link-button" onClick={() => setSelected(selected.length === rows.length ? [] : rows.map(row => row.hid))}>{selected.length === rows.length ? "Clear selection" : "Select all"}</button></div>
      <div className="item-results">{rows.map(row => <label className="queue-row" key={row.hid}><span><input type="checkbox" checked={selected.includes(row.hid)} onChange={event => setSelected(current => event.target.checked ? [...current, row.hid] : current.filter(hid => hid !== row.hid))}/></span><span><strong>{label(row)}</strong><small>{row.media_type ?? "ComicK title"} · HID {row.hid} · status {row.status ?? "not provided"}</small></span></label>)}</div>
    </section>}
    <p className="muted">CatalogDesk uses ComicK’s documented OAuth library permissions. Episode creation is unavailable unless ComicK provides the registered app with episodes:create and publishes a supported creation schema. Manga chapter publishing is not supported here.</p>
    <footer>CATALOGDESK <span>·</span> REMOTE LIBRARY CHANGES REQUIRE REVIEW</footer>
  </section></main>;
}
