"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type SearchResponse = {
  results: Record<string, unknown>[];
  sources_checked: string[];
  sources_not_checked: string[];
  errors: { source: string; detail: string }[];
};

function text(value: unknown, fallback = "") { return typeof value === "string" ? value : fallback; }

export default function SearchPage() {
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("all");
  const [mediaType, setMediaType] = useState("manga");
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (query.trim().length < 2) { setResponse(null); return; }
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setLoading(true); setError(""); setMessage("");
      try {
        const [remote, local] = await Promise.all([
          apiFetch(`/api/search?source=${encodeURIComponent(source)}&media_type=${mediaType}&q=${encodeURIComponent(query)}&limit=25`, { signal: controller.signal }),
          apiFetch(`/api/catalog?q=${encodeURIComponent(query)}&page_size=50`, { signal: controller.signal }),
        ]);
        if (!remote.ok || !local.ok) throw new Error(`Search failed (${!remote.ok ? remote.status : local.status})`);
        const [remoteData, localData] = await Promise.all([remote.json(), local.json()]);
        setResponse({ ...remoteData, results: [
          ...(localData.items ?? []).map((item: Record<string, unknown>) => ({ source: "catalog", ...item })),
          ...(remoteData.results ?? []),
        ] });
      } catch (reason) {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        setError(reason instanceof Error ? reason.message : "Search failed");
      } finally { if (!controller.signal.aborted) setLoading(false); }
    }, 350);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, source, mediaType]);

  async function importComicK(item: Record<string, unknown>) {
    const hid = text(item.provider_record_id);
    const title = text(item.source_title, hid);
    if (!hid || !title) return;
    setImporting(hid); setError(""); setMessage("");
    try {
      const result = await apiFetch(`/api/discovery/comick/${encodeURIComponent(hid)}/import`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_type: item.media_type === "anime" ? "anime" : "manga" }),
      });
      const data = await result.json();
      if (!result.ok) throw new Error(data.detail ?? `Catalog import failed (${result.status})`);
      setMessage(`Imported “${title}” to your local catalog.`);
      setResponse(current => current ? { ...current, results: [{ source: "catalog", ...(data.item ?? {}) }, ...current.results] } : current);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not import this title"); }
    finally { setImporting(""); }
  }

  const submit = (event: FormEvent) => event.preventDefault();
  return <main className="shell"><section className="page">
    <p className="eyebrow">LOCAL AND PROVIDER DISCOVERY</p><h1>Find a title</h1>
    <p className="intro">Search your catalog, enabled IMDb data, and ComicK’s documented catalog search when the OAuth connection grants library:read. Provider errors and unavailable sources are shown separately.</p>
    <form className="search-form" onSubmit={submit}>
      <input aria-label="Title or provider ID" value={query} onChange={event => setQuery(event.target.value)} placeholder="Title or IMDb ID (tt…)" />
      <select aria-label="Search provider" value={source} onChange={event => setSource(event.target.value)}><option value="all">All enabled providers</option><option value="imdb">IMDb</option><option value="comick">ComicK</option></select>
      <select aria-label="ComicK media type" value={mediaType} onChange={event => setMediaType(event.target.value)}><option value="manga">Manga</option><option value="anime">Anime</option></select>
      <button className="action" type="submit">Search</button>
    </form>
    {loading && <p className="muted">Searching selected sources…</p>}
    {error && <div role="alert" className="alert-box error">{error}</div>}
    {message && <div role="status" className="alert-box info">{message}</div>}
    {response && <>
      <p className="muted">Checked: {response.sources_checked.join(", ") || "none"} · Not checked: {response.sources_not_checked.join(", ") || "none"}</p>
      {response.errors.map((item, index) => <div className="panel muted" key={`${item.source}-${index}`}>{item.source}: {item.detail}</div>)}
      {response.results.length === 0 && !loading && <div className="panel muted">No results from sources that were checked. A disabled or failed source is not evidence that content is missing.</div>}
      {response.results.map((item, index) => {
        const comicK = item.source === "comick_catalog";
        const titleObject = item.title && typeof item.title === "object" ? item.title as Record<string, unknown> : {};
        const titleText = item.source_title ?? titleObject.titleText ?? item.title ?? item.tconst ?? item.hid ?? "Provider result";
        const description = text(item.description);
        const releaseYear = item.release_year === undefined || item.release_year === null ? "" : String(item.release_year);
        const key = `${String(item.source ?? "catalog")}-${String(item.provider_record_id ?? item.tconst ?? item.id ?? index)}`;
        return <article className="panel result" key={key}>
          <div className="step-heading"><span className="badge">{String(item.source ?? "catalog")}</span>{comicK && <span className="badge">{String(item.media_type ?? mediaType)}</span>}</div>
          <h3>{String(titleText)}</h3>
          {description.length > 0 && <p className="muted">{description}</p>}
          {comicK ? <p className="muted">ComicK HID: {String(item.provider_record_id)}{releaseYear ? ` · ${releaseYear}` : ""}</p>
            : item.source === "imdb_bulk" || item.source === "imdb_graphql" ? <p className="muted">IMDb ID: {String(item.tconst ?? "—")} · Parent: {String(item.parent_tconst ?? "—")}<br />Season {String(item.season_number ?? "—")} · Episode {String(item.episode_number ?? "—")} · Runtime {String(item.source_runtime_minutes ?? "Unavailable")} min</p>
              : <p className="muted">{String(item.content_kind ?? "Local catalog")}</p>}
          {comicK && <button className="action" disabled={!!importing} onClick={() => void importComicK(item)}>{importing === item.provider_record_id ? "Importing…" : "Import to local catalog"}</button>}
          {(item.source === "imdb_bulk" || item.source === "imdb_graphql") && item.source === "imdb_bulk" && item.record_type === "episode" && <Link className="inline-action" href={`/reconciliation/imdb/${encodeURIComponent(String(item.tconst))}`}>Preview IMDb reconciliation →</Link>}
          {item.provenance !== undefined && item.provenance !== null && <details><summary className="muted">Source provenance</summary><pre className="muted">{JSON.stringify(item.provenance, null, 2)}</pre></details>}
        </article>;
      })}
    </>}
  </section><footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer></main>;
}
