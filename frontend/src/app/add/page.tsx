"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type Title = {
  hid: string; title?: string; titles?: { title: string; lang?: string | null; is_default?: boolean }[];
  media_type?: "manga" | "anime"; year?: number | string | null; cover_url?: string | null;
  url?: string | null; total_units?: number | null; last_released_number?: string | null;
};
type Connection = { configured: boolean; connected: boolean; status: string; granted_scopes?: string[]; capabilities?: { library_read: boolean; library_write: boolean } };
type QueueDraft = { hid: string; title: string; media_type: "manga" | "anime"; operation: "add" | "update"; values: Record<string, unknown> };

const statusOptions = [
  [1, "Reading / Watching"], [2, "Completed"], [3, "On hold"], [4, "Dropped"], [5, "Plan to read / watch"],
] as const;

export default function AddToComickPage() {
  const [connection, setConnection] = useState<Connection | null>(null);
  const [mediaType, setMediaType] = useState<"manga" | "anime">("manga");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Title[]>([]);
  const [selected, setSelected] = useState<Title | null>(null);
  const [operation, setOperation] = useState<"add" | "update">("add");
  const [status, setStatus] = useState(1);
  const [progress, setProgress] = useState("");
  const [volume, setVolume] = useState("");
  const [rating, setRating] = useState("");
  const [drafts, setDrafts] = useState<QueueDraft[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [jobId, setJobId] = useState("");

  const loadConnection = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const response = await apiFetch("/api/comick/status");
      if (!response.ok) throw new Error(`Connection check failed (${response.status})`);
      const body = await response.json() as Connection;
      setConnection(body);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not check ComicK connection"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void loadConnection(); }, [loadConnection]);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (query.trim().length < 2) return;
    setBusy(true); setError(""); setMessage(""); setResults([]); setSelected(null);
    try {
      const response = await apiFetch(`/api/comick/search?q=${encodeURIComponent(query.trim())}&media_type=${mediaType}&limit=20`);
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `ComicK search failed (${response.status})`);
      setResults(body as Title[]);
      if (!body.length) setMessage("No ComicK matches came back. Try another title or its alternate name.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "ComicK search failed"); }
    finally { setBusy(false); }
  }

  function addDraft() {
    if (!selected) return;
    setError(""); setMessage("");
    if (drafts.some(item => item.hid === selected.hid)) { setError("This ComicK title is already in the review queue."); return; }
    const values: Record<string, unknown> = { status };
    if (operation === "update") {
      if (progress.trim()) values.progress = volume.trim() && mediaType === "manga"
        ? { number: progress.trim(), volume: volume.trim() }
        : { number: progress.trim() };
      if (rating) values.rating = Number(rating);
    }
    const titles = (selected.titles ?? []).map(item => item.title).filter(Boolean);
    setDrafts(current => [...current, { hid: selected.hid, title: selected.title ?? titles[0] ?? selected.hid,
      media_type: mediaType, operation, values }]);
    setSelected(null);
    setMessage("Added to the review list. Add another title or start the queue.");
  }

  async function submitQueue() {
    if (!drafts.length || !connection?.capabilities?.library_write) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const inputs = { items: drafts.map(item => ({ hid: item.hid, operation: item.operation, values: item.values })) };
      const previewResponse = await apiFetch("/api/tools/comick.library_batch/preview", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ inputs }) });
      const preview = await previewResponse.json();
      if (!previewResponse.ok) throw new Error(preview.detail ?? `ComicK preflight failed (${previewResponse.status})`);
      const planText = preview.plan.map((item: { title?: string; hid: string; status: string }) =>
        `• ${item.title ?? item.hid}: ${item.status.replaceAll("_", " ")}`).join("\n");
      if (preview.summary.blocked_not_followed > 0) {
        setError("One or more update targets are not in your ComicK library. Remove them or change them to Add, then preview again.");
        return;
      }
      if (!window.confirm(`ComicK preflight is complete. Review the plan:\n\n${planText}\n\nApprove and queue these operations?`)) return;
      const runResponse = await apiFetch("/api/tools/comick.library_batch/run", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preview_id: preview.preview_id, approved: true }) });
      const body = await runResponse.json();
      if (!runResponse.ok) throw new Error(body.detail ?? `Could not start ComicK operations (${runResponse.status})`);
      setJobId(body.job.id); setDrafts([]); setMessage("Approved queue created. CatalogDesk will process titles one by one and show each result.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not start the ComicK queue"); }
    finally { setBusy(false); }
  }

  const canRead = connection?.connected && connection.capabilities?.library_read;
  const canWrite = connection?.connected && connection.capabilities?.library_write;
  return <main className="shell"><section className="page">
    <p className="eyebrow">THE SIMPLE WAY TO UPDATE COMICK</p><h1>Add to ComicK</h1>
    <p className="intro">Choose a manga or anime title, decide what to update, review your list, and let CatalogDesk process each title in order.</p>
    {error && <div className="alert-box error" role="alert">{error}</div>}
    {message && <div className="alert-box info" role="status">{message}{jobId && <> <Link href="/imports">View queue {jobId.slice(0, 8)} →</Link></>}</div>}
    {loading ? <div className="panel muted">Checking ComicK connection…</div> : !canRead ? <section className="panel">
      <p className="eyebrow">COMICK ACCOUNT</p><h2>{connection?.configured ? "Connect your account to begin" : "Finish ComicK app setup"}</h2>
      <p className="muted">CatalogDesk needs ComicK permission to search the catalog. Library updates also need your approval of the `library:write` permission.</p>
      <Link className="action inline-action" href="/connections/comick">Open Connections →</Link>
    </section> : <div className="workflow-layout">
      <div className="workflow-main">
        <section className="panel">
          <div className="step-heading"><span className="step-number">1</span><div><p className="eyebrow">CHOOSE A TITLE TYPE</p><strong>What are you adding?</strong></div></div>
          <div className="choice-grid">
            {([["manga", "Manga & comics", "Manga, manhwa, manhua, webtoons and comics on ComicK"], ["anime", "Anime", "Anime titles available in the ComicK catalog"]] as const).map(([type, label, detail]) =>
              <button key={type} type="button" onClick={() => { setMediaType(type); setResults([]); setSelected(null); setQuery(""); }} className={`choice-card ${mediaType === type ? "selected" : ""}`} aria-pressed={mediaType === type}><strong>{label}</strong><small>{detail}</small></button>)}
          </div>
        </section>

        <section className="panel">
          <div className="step-heading"><span className="step-number">2</span><div><p className="eyebrow">FIND IT ON COMICK</p><strong>Search the ComicK catalog</strong></div></div>
          <form className="search-form" onSubmit={search}><input className="workflow-input" aria-label="Search ComicK titles" value={query} onChange={event => setQuery(event.target.value)} placeholder="Type a title or alternate name"/><button className="action" disabled={busy || query.trim().length < 2}>{busy ? "Searching…" : "Search"}</button></form>
          {results.length === 0 && !busy && <p className="muted">Search uses ComicK's catalog and stable title IDs. Other metadata providers are not connected yet.</p>}
          {results.map(title => {
            const alternates = (title.titles ?? []).filter(item => item.title !== title.title).slice(0, 3);
            return <article key={title.hid} className={`title-result ${selected?.hid === title.hid ? "selected" : ""}`}>
              {title.cover_url ? <img className="title-cover" src={title.cover_url} alt={`Cover for ${title.title ?? "ComicK title"}`} /> : <span aria-hidden="true" className="title-cover-empty">C</span>}
              <div><strong>{title.title ?? title.hid}</strong><p className="muted">{mediaType === "anime" ? "Anime" : "Manga / comic"}{title.year ? ` · ${title.year}` : ""}{title.total_units ? ` · ${title.total_units} units` : ""}</p>{alternates.length > 0 && <small>{alternates.map(item => item.title).join(" · ")}</small>}</div>
              <button type="button" className="secondary-button" onClick={() => setSelected(title)}>{selected?.hid === title.hid ? "Selected" : "Choose"}</button>
            </article>;
          })}
        </section>

        {selected && <section className="panel">
          <div className="step-heading"><span className="step-number">3</span><div><p className="eyebrow">WHAT SHOULD COMICK CHANGE?</p><strong>{selected.title ?? selected.hid}</strong></div></div>
          <div className="choice-grid">
            <button type="button" className={`choice-card ${operation === "add" ? "selected" : ""}`} onClick={() => setOperation("add")}><strong>Add to my library</strong><small>Follow this title as reading or watching. Existing follows are skipped.</small></button>
            <button type="button" className={`choice-card ${operation === "update" ? "selected" : ""}`} onClick={() => setOperation("update")}><strong>Update my library entry</strong><small>Change status and optionally save your latest chapter or episode and rating.</small></button>
          </div>
          <div className="form-grid">
            <label>Status<select className="workflow-select" value={status} onChange={event => setStatus(Number(event.target.value))}>{statusOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
            {operation === "update" && <>
              <label>Last chapter or episode (optional)<input className="workflow-input" value={progress} onChange={event => setProgress(event.target.value)} placeholder="For example: 12.5"/></label>
              {mediaType === "manga" && <label>Volume (optional)<input className="workflow-input" value={volume} onChange={event => setVolume(event.target.value)} placeholder="For example: 3"/></label>}
              <label>Rating (optional)<select className="workflow-select" value={rating} onChange={event => setRating(event.target.value)}><option value="">Leave current rating unchanged</option>{Array.from({ length: 10 }, (_, index) => index + 1).map(value => <option key={value} value={value}>{value} / 10</option>)}</select></label>
            </>}
          </div>
          {operation === "update" && <p className="muted">Progress accepts a chapter or episode number, including decimals. ComicK updates saved progress; it does not create a chapter or episode.</p>}
          {!canWrite && <div className="alert-box info">This connection is read-only. Grant ComicK library write permission in Connections before adding updates.</div>}
          <div className="workflow-actions"><button className="action" type="button" disabled={!canWrite} onClick={addDraft}>Add to review list</button><button className="secondary-button" type="button" onClick={() => setSelected(null)}>Choose another title</button></div>
        </section>}
      </div>
      <aside className="panel queue-panel">
        <p className="eyebrow">STEP 4 · REVIEW &amp; START</p><h2>Your list <span className="muted">({drafts.length})</span></h2>
        {drafts.length === 0 ? <div className="empty-state">Choose a ComicK title to add it here.</div> : drafts.map((item, index) => <div className="queue-row" key={item.hid}>
          <div><strong>{index + 1}. {item.title}</strong><small>{item.operation === "add" ? "Add library follow" : "Update library"} · {item.media_type}</small></div>
          <button className="link-button" type="button" aria-label={`Remove ${item.title}`} onClick={() => setDrafts(current => current.filter(row => row.hid !== item.hid))}>Remove</button>
        </div>)}
        <div className="workflow-actions"><button className="action" type="button" disabled={!drafts.length || !canWrite || busy} onClick={() => void submitQueue()}>{busy ? "Starting…" : "Review & start queue"}</button><button className="secondary-button" type="button" disabled={!drafts.length} onClick={() => setDrafts([])}>Clear list</button></div>
        {drafts.length > 0 && <p className="muted">CatalogDesk checks each title first, skips existing follows, and saves a result per title. If one fails, it continues.</p>}
        <hr/>
        <p className="eyebrow">WHAT THIS CAN DO</p>
        <p className="muted">Add manga/anime follows and update ComicK library status, progress and rating.</p>
        <p className="muted">ComicK episode creation and chapter publishing are not available through the documented API. For local records, use <Link href="/catalog">My Catalog</Link>.</p>
      </aside>
    </div>}
    <footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer>
  </section></main>;
}
