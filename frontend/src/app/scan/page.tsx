"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type Chapter = { id: string; series_id: string; number: string; title?: string };
type Series = { id: string; title: string };
type Manifest = { provider: string; edition: string; language?: string; expected_page_count?: number; listed_page_count: number; missing_page_numbers: number[]; reported_unavailable_pages: number[]; status: string };
type Report = { chapter_id: string; chapter_number: string; chapter_title?: string; series_title?: string; edition: string; language?: string; manifests: Manifest[]; comparisons: { providers: string[]; possible_page_count_difference?: number | null; status: string; note: string }[]; status: string };

export default function ScanCompletenessPage() {
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [series, setSeries] = useState<Series[]>([]);
  const [reports, setReports] = useState<Report[]>([]);
  const [chapterId, setChapterId] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [complete, setComplete] = useState(true);

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [chapterResponse, seriesResponse, reportResponse] = await Promise.all([
        apiFetch("/api/chapters?page=1&page_size=100"),
        apiFetch("/api/catalog?page=1&page_size=100"),
        apiFetch("/api/scan/completeness?page=1&page_size=100"),
      ]);
      if (!chapterResponse.ok || !seriesResponse.ok || !reportResponse.ok) throw new Error("Could not load scan completeness data.");
      const [chapterData, seriesData, reportData] = await Promise.all([chapterResponse.json(), seriesResponse.json(), reportResponse.json()]);
      setChapters(chapterData.items ?? []); setSeries(seriesData.items ?? []); setReports(reportData.items ?? []);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load scan data."); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function saveManifest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); const formElement = event.currentTarget; setSaving(true); setError(""); setMessage("");
    const form = new FormData(event.currentTarget);
    const rawCount = String(form.get("expected_page_count") ?? "").trim();
    const pageCount = rawCount ? Number(rawCount) : null;
    const rawPages = String(form.get("page_numbers") ?? "").trim();
    const pageNumbers = rawPages ? rawPages.split(",").map(value => Number(value.trim())) : [];
    if (pageNumbers.some(number => !Number.isInteger(number) || number < 1) || new Set(pageNumbers).size !== pageNumbers.length) {
      setError("Enter unique positive page numbers separated by commas."); setSaving(false); return;
    }
    if (pageCount !== null && (!Number.isInteger(pageCount) || pageCount < 0 || pageCount > 10000)) {
      setError("Expected page count must be a whole number from 0 to 10,000."); setSaving(false); return;
    }
    const pages = pageNumbers.map(number => ({ number }));
    try {
      const response = await apiFetch("/api/scan/manifests", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chapter_id: chapterId, provider: form.get("provider"), edition: form.get("edition") || "default",
          language: form.get("language") || null, expected_page_count: pageCount,
          pages, source_check_complete: complete }) });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Could not save manifest (${response.status}).`);
      setMessage("Page listing saved. Differences are advisory and do not confirm missing scans."); formElement.reset(); setChapterId("");
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save manifest."); }
    finally { setSaving(false); }
  }

  return <main className="shell"><section className="page">
    <p className="eyebrow">SCAN COMPLETENESS</p><h1>Compare page listings</h1>
    <p className="intro">Compare page counts and page-number manifests supplied by authorized sources or your own permitted records. CatalogDesk does not fetch or transfer scan images here.</p>
    {error && <div className="panel error" role="alert">{error}</div>}{message && <p className="success" role="status">{message}</p>}
    <details className="panel"><summary>Add an authorized page listing</summary>
      <form className="form-grid" onSubmit={saveManifest}>
        <label>Chapter<select className="workflow-select" required value={chapterId} onChange={event => setChapterId(event.target.value)}><option value="">Choose a chapter</option>{chapters.map(chapter => <option key={chapter.id} value={chapter.id}>{series.find(item => item.id === chapter.series_id)?.title ?? "Series"} · Chapter {chapter.number}{chapter.title ? ` — ${chapter.title}` : ""}</option>)}</select></label>
        <label>Source name<input required name="provider" maxLength={80} placeholder="For example: authorized export" /></label>
        <label>Edition<input name="edition" maxLength={120} placeholder="Standard, omnibus, etc." /></label>
        <label>Language<input name="language" maxLength={30} placeholder="en, ja, ko…" /></label>
        <label>Expected pages<input name="expected_page_count" type="number" min="0" max="10000" /></label>
        <label>Listed page numbers<input name="page_numbers" placeholder="1, 2, 3, 4" /><small>Enter page numbers reported by the source. Leave blank if none were available.</small></label>
        <label className="check"><input type="checkbox" checked={complete} onChange={event => setComplete(event.target.checked)} /> Source check completed successfully</label>
        <button className="action" disabled={saving || !chapterId}>{saving ? "Saving…" : "Save page listing"}</button>
      </form>
    </details>
    <div className="workflow-actions"><button className="secondary-button" onClick={() => void load()} disabled={loading}>Refresh</button><span className="muted">{reports.length} chapter report{reports.length === 1 ? "" : "s"}</span></div>
    {loading ? <div className="panel muted">Loading page listings…</div> : reports.length === 0 ? <div className="empty-state">No page manifests yet. Save a listing from an authorized source to compare chapter scan metadata.</div> : reports.map(report => <article className="panel" key={`${report.chapter_id}-${report.edition}-${report.language ?? ""}`}>
      <span className="badge">{report.status.replaceAll("_", " ")}</span><h2>{report.series_title ?? "Series"} · Chapter {report.chapter_number}{report.chapter_title ? ` — ${report.chapter_title}` : ""}</h2>
      <p className="muted">Edition: {report.edition} · Language: {report.language ?? "not specified"}</p>
      {report.manifests.map(manifest => <p className="muted" key={`${manifest.provider}-${manifest.edition}`}>{manifest.provider}: {manifest.listed_page_count} listed / {manifest.expected_page_count ?? "unknown"} expected · {manifest.status.replaceAll("_", " ")}{manifest.missing_page_numbers.length ? ` · Unlisted numbers: ${manifest.missing_page_numbers.join(", ")}` : ""}{manifest.reported_unavailable_pages.length ? ` · Source reports unavailable: ${manifest.reported_unavailable_pages.join(", ")}` : ""}</p>)}
      {report.comparisons.map((comparison, index) => <div className="alert-box info" key={`${comparison.providers.join("-")}-${index}`}>{comparison.providers.join(" vs ")}: {comparison.possible_page_count_difference ? `${comparison.possible_page_count_difference} page count difference. ` : ""}{comparison.note}</div>)}
    </article>)}
  </section></main>;
}
