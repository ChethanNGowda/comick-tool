"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
type Item = Record<string, unknown> & { id?: string; title?: string; number?: string; episode_number?: string; content_kind?: string; record_type?: string; gaps?: string[] };
type SeriesChoice = { id: string; title: string; content_kind?: string };
type Job = { id: string; type: string; state: string; attempts: number; progress?: { current?: number; total?: number|null; message?: string }; error?: { type?: string; message?: string } };

export function CatalogPage({ title, description, endpoint, createType, filter }: { title: string; description: string; endpoint: string; createType?: "series"|"chapters"|"episodes"; filter?: string }) {
  const [items, setItems] = useState<Item[]>([]); const [query, setQuery] = useState(""); const [loading, setLoading] = useState(true);
  const [error, setError] = useState(""); const [message, setMessage] = useState(""); const [saving, setSaving] = useState(false);
  const [seriesChoices, setSeriesChoices] = useState<SeriesChoice[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]); const [queueCounts, setQueueCounts] = useState<Record<string,number>>({}); const [jobError, setJobError] = useState(""); const [queueBusy, setQueueBusy] = useState(false);
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const params = new URLSearchParams({ page:"1", page_size:"100" }); if (query.trim()) params.set("q", query.trim()); if (filter) params.set("content_kind", filter);
      const response = await apiFetch(`/api/${endpoint}?${params}`); if (!response.ok) throw new Error(`API returned ${response.status}`);
      const data = await response.json(); setItems(Array.isArray(data) ? data : (data.items ?? []));
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load catalog"); }
    finally { setLoading(false); }
  }, [endpoint, filter, query]);
  useEffect(() => { const timer = window.setTimeout(() => void load(), 250); return () => window.clearTimeout(timer); }, [load]);
  useEffect(() => {
    if (!createType || createType === "series") return;
    apiFetch("/api/catalog?page=1&page_size=100").then(async response => {
      if (!response.ok) throw new Error(`API returned ${response.status}`);
      const data = await response.json(); setSeriesChoices(data.items ?? []);
    }).catch(() => setSeriesChoices([]));
  }, [createType]);
  const loadJobs = useCallback(async () => {
    try { const response=await apiFetch("/api/jobs?limit=50"); if(!response.ok) throw new Error(`API returned ${response.status}`); const data=await response.json(); setJobs(data.items ?? []); setQueueCounts(data.counts ?? {}); setJobError(""); }
    catch(e){ setJobError(e instanceof Error ? e.message : "Could not load import jobs"); }
  }, []);
  useEffect(() => { if (title !== "Import Manager") return; void loadJobs(); const timer=window.setInterval(()=>void loadJobs(),4000); return ()=>window.clearInterval(timer); }, [title,loadJobs]);
  async function enqueueIMDb(){ setQueueBusy(true); setJobError(""); try { const response=await apiFetch("/api/jobs/imdb-bulk-import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({})}); const data=await response.json(); if(!response.ok) throw new Error(data.detail ?? `API returned ${response.status}`); setMessage("IMDb import job queued."); await loadJobs(); } catch(e){ setJobError(e instanceof Error ? e.message : "Could not queue IMDb import"); } finally { setQueueBusy(false); } }
  async function cancelJob(id:string){ setJobError(""); try { const response=await apiFetch(`/api/jobs/${encodeURIComponent(id)}/cancel`,{method:"POST"}); const data=await response.json(); if(!response.ok) throw new Error(data.detail ?? `API returned ${response.status}`); await loadJobs(); } catch(e){ setJobError(e instanceof Error ? e.message : "Could not cancel job"); } }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!createType) return; setSaving(true); setError(""); setMessage("");
    const form = event.currentTarget; const data = new FormData(form); const body: Record<string, unknown> = {};
    data.forEach((value, key) => { const text = String(value).trim(); if (!text) return; body[key] = key === "season_number" || key === "runtime_minutes" ? Number(text) : text; });
    if (createType === "series") body.content_kind = data.get("content_kind");
    try { const response = await apiFetch(`/api/${createType === "series" ? "catalog" : createType}`, { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) });
      const result = await response.json(); if (!response.ok) throw new Error(result.detail ?? `API returned ${response.status}`);
      form.reset(); setMessage("Record saved."); await load();
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save record"); }
    finally { setSaving(false); }
  }
  async function archive(id: string) { setError(""); try { const response = await apiFetch(`/api/${endpoint}/${id}`, {method:"DELETE"}); if (!response.ok) throw new Error(`API returned ${response.status}`); setMessage("Record archived."); await load(); } catch(e) { setError(e instanceof Error ? e.message : "Could not archive record"); } }
  return <main className="shell"><header><a className="brand" href="/"><span className="mark">C</span><span>CatalogDesk</span></a><nav><a href="/search">Search</a><a href="/catalog">My Catalog</a><a href="/manga">Manga & Comics</a><a href="/anime">Anime</a><a href="/chapters">Chapters</a><a href="/missing">Missing</a><a href="/duplicates">Duplicates</a><a href="/title-completion">Titles</a><a href="/imports">Imports</a><a href="/sources">Sources</a><a href="/connections/comick">Connections</a><a href="/history">History</a></nav><span className="private">PRIVATE</span></header><section className="page"><p className="eyebrow">PRIVATE CATALOG</p><h1>{title}</h1><p className="intro">{description}</p>
    <div className="search-form"><input aria-label={`Search ${title}`} placeholder="Filter by title or number" value={query} onChange={e=>setQuery(e.target.value)}/><button className="action" onClick={()=>void load()}>Refresh</button></div>
    {message && <p role="status" className="success">{message}</p>}{error && <div role="alert" className="panel error">{error}</div>}
    {title === "Import Manager" && <section className="panel"><p className="eyebrow">LOCAL BACKGROUND QUEUE</p><h2>IMDb official dataset import</h2><p>Streams official IMDb TSV files from the configured local dataset folder. The connector must be enabled for individual personal use in .env.</p><div className="search-form"><button className="action" disabled={queueBusy} onClick={()=>void enqueueIMDb()}>{queueBusy?"Queueing…":"Queue IMDb import"}</button><a href="/sources">Review source and licence status</a><button onClick={()=>void loadJobs()}>Refresh jobs</button></div>{jobError&&<p role="alert" className="error">{jobError}</p>}<p className="muted">Pending {queueCounts.pending??0} · Running {queueCounts.running??0} · Failed {queueCounts.failed??0}</p>{jobs.length===0?<p className="muted">No background jobs yet.</p>:<div className="table-wrap"><table><thead><tr><th>Job</th><th>Status</th><th>Progress</th><th>Attempts</th><th>Details</th></tr></thead><tbody>{jobs.map(job=><tr key={job.id}><td>{job.type}<small>{job.id}</small></td><td>{job.state}</td><td>{job.progress?.message??"—"}{job.progress?.current?` (${job.progress.current})`:""}</td><td>{job.attempts}</td><td>{job.error?.message??(job.state==="pending"||job.state==="running"?<button className="link-button" onClick={()=>void cancelJob(job.id)}>Cancel</button>:"")}</td></tr>)}</tbody></table></div>}</section>}
    {createType && <details className="panel"><summary>Add {createType === "series" ? "series" : createType.slice(0,-1)}</summary><form className="form-grid" onSubmit={create}>
      {createType === "series" ? <><label>Title<input required name="title"/></label><label>Original title<input name="original_title"/></label><label>Content type<select name="content_kind" defaultValue={filter?.split(",")[0] ?? "manga"}><option value="manga">Manga</option><option value="manhwa">Manhwa</option><option value="manhua">Manhua</option><option value="webtoon">Webtoon</option><option value="comic">Comic</option><option value="graphic_novel">Graphic novel</option><option value="anime">Anime</option><option value="movie">Movie</option></select></label><label>Original language<input name="original_language"/></label></> : <><label>Choose a series<select className="workflow-select" required name="series_id" defaultValue=""><option value="">Select a series</option>{seriesChoices.filter(series => createType !== "episodes" || ["anime", "movie", "ova", "ona", "special"].includes(series.content_kind ?? "")).map(series => <option key={series.id} value={series.id}>{series.title} · {series.content_kind ?? "series"}</option>)}</select></label>{seriesChoices.length === 0 && <p className="muted">Add a series to your local catalog first, then choose it here.</p>}{createType === "episodes" && <label>Season number (optional)<input name="season_number" type="number" min="0"/></label>}<label>{createType === "episodes" ? "Episode number" : "Chapter number"}<input required name={createType === "episodes" ? "episode_number" : "number"}/></label><label>{createType === "episodes" ? "Episode title" : "Chapter title"}<input name="title"/></label>{createType === "episodes" ? <label>Runtime minutes<input name="runtime_minutes" type="number" min="0" step="0.1"/></label> : <label>Page count<input name="page_count" type="number" min="0"/></label>}</>}
      <button className="action" disabled={saving}>{saving ? "Saving…" : "Save record"}</button></form></details>}
    {loading ? <div className="panel muted">Loading catalog…</div> : !error && items.length === 0 ? <div className="panel muted">No records yet. Add a record above or change the search.</div> : <div className="panel table-wrap"><table><thead><tr><th>Title / number</th><th>Type</th><th>Series</th><th>Details</th><th>Actions</th></tr></thead><tbody>{items.map((item,i)=><tr key={String(item.id ?? i)}><td><strong>{String(item.title ?? item.number ?? item.episode_number ?? "Untitled")}</strong><small>{String(item.id ?? "")}</small></td><td>{String(item.content_kind ?? item.record_type ?? "—")}</td><td>{String(item.series_id ?? "—")}</td><td>{item.gaps ? item.gaps.join(", ") : item.runtime_minutes ? `${item.runtime_minutes} min` : item.page_count ? `${item.page_count} pages` : ""}</td><td>{item.id && endpoint !== "catalog/completeness" && <><a href={`/history?record=${encodeURIComponent(item.id)}`}>History</a><button className="link-button" onClick={()=>void archive(item.id!)}>Archive</button></>}</td></tr>)}</tbody></table></div>}
  </section><footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer></main>;
}
