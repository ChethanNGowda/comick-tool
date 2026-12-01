"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiFetch } from "../../lib/api";

type DuplicateRecord = { id: string; record_type: string; title: string; number?: string | number | null; language?: string | null; series_id?: string | null; series_title?: string | null };
type DuplicateGroup = { record_type: string; normalized_title: string; candidate_basis: string; items: DuplicateRecord[] };

export default function DuplicatesPage() {
  const [groups, setGroups] = useState<DuplicateGroup[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [scanComplete, setScanComplete] = useState(true);
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const response = await apiFetch("/api/duplicates?page=1&page_size=100");
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `API returned ${response.status}`);
      setGroups(body.items ?? []); setNote(body.note ?? ""); setScanComplete(body.scan_complete !== false);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load duplicate candidates"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  return <main className="shell">
    <header><Link className="brand" href="/"><span className="mark">C</span><span>CatalogDesk</span></Link><nav>
      <a href="/search">Search</a><a href="/catalog">My Catalog</a><a href="/manga">Manga &amp; Comics</a><a href="/anime">Anime</a><a href="/chapters">Chapters</a><a href="/missing">Missing</a><a href="/duplicates">Duplicates</a><a href="/imports">Imports</a><a href="/sources">Sources</a><a href="/history">History</a>
    </nav><span className="private">PRIVATE</span></header>
    <section className="page"><p className="eyebrow">CATALOG QUALITY</p><h1>Duplicate candidates</h1>
      <p className="intro">Review records with an exact normalized title in the same catalog scope. Similar titles are not automatically merged.</p>
      <div className="search-form"><button className="action" onClick={() => void load()} disabled={loading}>{loading ? "Checking…" : "Recheck catalog"}</button></div>
      {note && <p className="muted" role="status">{note}</p>}
      {!scanComplete && <div role="status" className="panel error">The scan reached its 20,000-record safety cap for at least one record type. Results are incomplete; narrow the catalog before treating this as a full duplicate review.</div>}
      {error && <div role="alert" className="panel error">{error}</div>}
      {loading ? <div className="panel muted">Checking catalog records…</div> : !error && groups.length === 0 ? <div className="panel muted">No exact-title duplicate candidates found.</div> : !error && groups.map((group, index) => <section className="panel" key={`${group.record_type}-${group.normalized_title}-${index}`}>
        <p className="eyebrow">{group.record_type}</p><h2>{group.items[0]?.title}</h2><p className="muted">{group.candidate_basis}</p>
        <div className="table-wrap"><table><thead><tr><th>Record</th><th>Series</th><th>Number</th><th>Language</th><th>Review</th></tr></thead><tbody>
          {group.items.map(item => <tr key={item.id}><td>{item.title}<small>{item.id}</small></td><td>{item.series_title ?? "—"}</td><td>{item.number ?? "—"}</td><td>{item.language ?? "—"}</td><td><a href={`/history?record=${encodeURIComponent(item.id)}`}>View history</a></td></tr>)}
        </tbody></table></div>
      </section>)}
    </section><footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer>
  </main>;
}
