// SPDX-License-Identifier: GPL-3.0-only

"use client";

import { useEffect, useMemo, useState } from "react";
import { Download, ExternalLink, FileJson, RotateCw, Search, Share2 } from "lucide-react";
import { Button } from "@/components/atoms/Button";
import { Card } from "@/components/molecules/Card";
import { Select, TextInput } from "@/components/atoms/TextInput";
import { Field } from "@/components/molecules/Field";
import { FileEditor } from "@/features/files/components/FileEditor";
import { ScriptForm } from "@/features/tools/components/ScriptForm";
import { useToolFile } from "@/features/files/useToolFile";
import { buildComixPayload } from "@/lib/comickComixImport.mjs";
import type { FieldValues } from "@/types/tools";
import type { FlowProps } from "../types";
import styles from "./ComickComixFlow.module.css";

type Chapter = { source?: string; id?: string; number?: string; title?: string; language?: string; group?: string; release_date?: string; url?: string };
type Result = { status: string; categories?: string[]; comick?: Chapter | null; comix?: Chapter | null; confidence?: number; differences?: string[]; source?: string; records?: Chapter[]; number?: string; language?: string };
type SearchTitle = { hid: string; slug: string; title: string; alternate_titles: string[]; year: number | null; country: string | null; media_type: string; url: string };
type Report = {
  compared_at: string;
  comick: { slug: string; title?: { title?: string; name?: string }; chapter_count: number; retrieval: string };
  comix: { title: { name?: string; title?: string }; chapter_count: number; retrieval: string; freshness?: string };
  title_match?: { confidence: number; status: string; review_required: boolean };
  dashboard?: Record<string, number>;
  summary: Record<string, number>;
  results: Result[];
  warnings: string[];
};

const csvCell = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;

function safeSourceUrl(value?: string) {
  if (!value) return "";
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch {
    return "";
  }
}

function download(name: string, value: string, type: string) {
  const url = URL.createObjectURL(new Blob([value], { type }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  URL.revokeObjectURL(url);
}

function ComixChapterImport({ toolId, path }: { toolId: string; path: string }) {
  const { save } = useToolFile(toolId, path);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [rows, setRows] = useState("");
  const [complete, setComplete] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [savedCount, setSavedCount] = useState<number | null>(null);

  async function importRows() {
    setError("");
    setSavedCount(null);
    try {
      const payload = buildComixPayload({ title, url, rows, complete });
      setSaving(true);
      await save(`${JSON.stringify(payload, null, 2)}\n`);
      setSavedCount(payload.chapters.length);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Could not import Comix chapters.");
    } finally {
      setSaving(false);
    }
  }

  return <Card title="Import Comix chapters" description="Copy the chapter rows from Comix and paste them here. Save them before running the comparison; no JSON editing needed.">
    <div className={styles.importForm}>
      <Field label="Comix title">
        {(id) => <TextInput id={id} value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Title shown on Comix" />}
      </Field>
      <Field label="Comix title URL or slug">
        {(id) => <TextInput id={id} value={url} onChange={(event) => setUrl(event.target.value)} placeholder="Comix URL or slug, e.g. rm2xv-title-name" />}
      </Field>
      <Field label="Chapter rows" hint={'Paste rows as copied from Comix, JSON with a top-level chapters array, or pipe-separated rows: “54 | Chapter title | en | Group”.'}>
        {(id) => <textarea id={id} className={styles.chapterInput} value={rows} onChange={(event) => setRows(event.target.value)} rows={7} />}
      </Field>
      <p className={styles.note}>Comix display rows provide chapter number and group only. Use pipe-separated rows to include title, language, date, or chapter URL when available; unknown fields stay unverified.</p>
      <label className={styles.completeCheck}>
        <input type="checkbox" checked={complete} onChange={(event) => setComplete(event.target.checked)} />
        I copied every Comix chapter page
      </label>
      <p className={styles.note}>For a full comparison, copy each Comix page and append its rows at the end of this box. Leave this unchecked if you pasted only some pages; those absences won’t be reported as missing.</p>
      <Button variant="secondary" onClick={() => void importRows()} disabled={saving}>{saving ? "Importing…" : "Convert and save chapters"}</Button>
      {error && <p className={styles.warning} role="alert">{error}</p>}
      {savedCount !== null && <p className={styles.note} role="status">Saved {savedCount} Comix chapter rows.</p>}
    </div>
  </Card>;
}

function ComparisonReport({ toolId, path, refreshKey }: { toolId: string; path: string; refreshKey: number }) {
  const { data, loading, error, revalidate } = useToolFile(toolId, path);
  const [filter, setFilter] = useState("scan_missing_on_comick");
  const [sort, setSort] = useState<"chapter" | "status">("chapter");
  useEffect(() => { if (refreshKey) void revalidate(); }, [refreshKey, revalidate]);
  const report = useMemo(() => {
    try { return data?.content ? JSON.parse(data.content) as Report : null; } catch { return null; }
  }, [data?.content]);
  const rows = useMemo(() => {
    const expanded = (report?.results ?? []).flatMap((row) => row.status === "duplicate"
      ? (row.records ?? []).map((record) => ({ ...row, comick: row.source === "comick" ? record : row.comick, comix: row.source === "comix" ? record : row.comix }))
      : [row]);
    return expanded.filter((row) => filter === "all" || (row.categories ?? [row.status]).includes(filter)).sort((a, b) => {
      if (sort === "status") return a.status.localeCompare(b.status) || String(a.comick?.number ?? a.comix?.number ?? a.number ?? "").localeCompare(String(b.comick?.number ?? b.comix?.number ?? b.number ?? ""), undefined, { numeric: true });
      return String(a.comick?.number ?? a.comix?.number ?? a.number ?? "").localeCompare(String(b.comick?.number ?? b.comix?.number ?? b.number ?? ""), undefined, { numeric: true }) || a.status.localeCompare(b.status);
    });
  }, [report, filter, sort]);

  if (loading) return <Card title="Comparison results"><p>Loading the latest report…</p></Card>;
  if (error) return <Card title="Comparison results"><p role="alert">{error.message}</p><Button variant="secondary" onClick={() => void revalidate()}><RotateCw size={14} /> Retry</Button></Card>;
  if (!report) return <Card title="Comparison results" description="Run a comparison to populate this view."><p className={styles.empty}>The report will appear here after the ComicK request succeeds.</p></Card>;

  const csv = ["status,number,comick_id,comix_id,comick_title,comix_title,comick_language,comix_language,comick_group,comix_group,comick_url,comix_url,confidence,differences", ...rows.map((row) => [row.status, row.comick?.number ?? row.comix?.number ?? row.number, row.comick?.id, row.comix?.id, row.comick?.title, row.comix?.title, row.comick?.language, row.comix?.language, row.comick?.group, row.comix?.group, row.comick?.url, row.comix?.url, row.confidence, row.differences?.join(";")].map(csvCell).join(","))].join("\r\n");
  const summary = Object.entries(report.summary ?? {});
  const metrics = Object.entries(report.dashboard ?? report.summary ?? {});
  const missingScanCount = report.summary?.scan_missing_on_comick ?? 0;
  const comickTitle = report.comick.title?.title ?? report.comick.title?.name ?? report.comick.slug;
  const comixTitle = report.comix.title?.name ?? report.comix.title?.title ?? "Selected Comix title";
  return <Card title="Comparison results" description={`${comickTitle} ↔ ${comixTitle} · ${new Date(report.compared_at).toLocaleString()}`}>
    <div className={styles.toolbar}>
      <Button variant="secondary" onClick={() => void revalidate()}><RotateCw size={14} /> Reload report</Button>
      <Button variant="secondary" onClick={() => download("comick-comix-comparison.json", data!.content, "application/json")}><FileJson size={14} /> Export JSON</Button>
      <Button variant="secondary" onClick={() => download(filter === "scan_missing_on_comick" ? "comick-missing-scan-groups.csv" : "comick-comix-comparison.csv", csv, "text/csv;charset=utf-8")}><Download size={14} /> {filter === "scan_missing_on_comick" ? "Export missing scans CSV" : "Export visible CSV"}</Button>
      <Button variant="ghost" onClick={() => void navigator.clipboard.writeText(data!.content)}><Share2 size={14} /> Copy JSON</Button>
    </div>
    <div className={styles.metrics} aria-label="Comparison summary">
      {metrics.map(([status, count]) => <div key={status}><strong>{count}</strong><span>{status.replaceAll("_", " ")}</span></div>)}
    </div>
    {report.title_match && <p className={styles.warning}>Title match confidence: {Math.round(report.title_match.confidence * 100)}% ({report.title_match.status.replaceAll("_", " ")}). Confirm the selected titles manually; no title match is automatic.</p>}
    <p className={styles.note}>ComicK data: {report.comick.retrieval}. Comix data: {report.comix.retrieval}{report.comix.freshness ? ` · freshness ${report.comix.freshness.replaceAll("_", " ")}` : ""}.</p>
    <p className={styles.note}>Missing scans are checked by exact chapter number and scan group. Unknown ComicK groups are not reported as missing. This view is read-only.</p>
    {report.warnings?.map((warning) => <p className={styles.warning} key={warning}>{warning}</p>)}
    <div className={styles.filters}>
      <Field label="Show">{(id) => <Select id={id} value={filter} onChange={(event) => setFilter(event.target.value)}><option value="scan_missing_on_comick">Comix scan groups missing on ComicK ({missingScanCount})</option><option value="all">All categories</option>{summary.filter(([status]) => status !== "scan_missing_on_comick").map(([status]) => <option key={status} value={status}>{status.replaceAll("_", " ")}</option>)}</Select>}</Field>
      <Field label="Sort by">{(id) => <Select id={id} value={sort} onChange={(event) => setSort(event.target.value as "chapter" | "status")}><option value="chapter">Chapter</option><option value="status">Status</option></Select>}</Field>
      <span>{rows.length} result{rows.length === 1 ? "" : "s"}</span>
    </div>
    <div className={styles.tableWrap}>
      <table className={styles.table}><thead><tr><th>Chapter</th><th>ComicK</th><th>Comix</th><th>Status</th><th>Details</th></tr></thead>
        <tbody>{rows.map((row, index) => <tr key={`${row.status}-${row.comick?.id ?? ""}-${row.comix?.id ?? ""}-${index}`}>
          <td>{row.comick?.number ?? row.comix?.number ?? row.number ?? "Unnumbered"}</td>
          <td>{row.comick ? <>{row.comick.title || "Untitled"}<small>{row.comick.language || "Language unknown"}{row.comick.group ? ` · ${row.comick.group}` : ""}{safeSourceUrl(row.comick.url) && <> · <a href={safeSourceUrl(row.comick.url)} target="_blank" rel="noreferrer" aria-label="Open ComicK source"><ExternalLink size={12} /></a></>}</small></> : "—"}</td>
          <td>{row.comix ? <>{row.comix.title || "Untitled"}<small>{row.comix.language || "Language unknown"}{row.comix.group ? ` · ${row.comix.group}` : ""}{safeSourceUrl(row.comix.url) && <> · <a href={safeSourceUrl(row.comix.url)} target="_blank" rel="noreferrer" aria-label="Open Comix source"><ExternalLink size={12} /></a></>}</small></> : "—"}</td>
          <td>{(row.categories ?? [row.status]).map((category) => <span className={styles.badge} key={category}>{category.replaceAll("_", " ")}</span>)}</td>
          <td>{[...(row.differences ?? []), row.confidence != null && (row.status === "possible_numbering_mismatch" || row.status === "uncertain_match") ? `${Math.round(row.confidence * 100)}% confidence · manual review` : ""].filter(Boolean).join(" · ") || "—"}</td>
        </tr>)}</tbody>
      </table>
      {!rows.length && <p className={styles.empty}>{filter === "scan_missing_on_comick" ? "No verifiable Comix scan groups are missing on ComicK for these imported rows." : "No comparison results match this filter."}</p>}
    </div>
  </Card>;
}

export function ComickComixFlow({ tool, busy, onStarted, refreshKey }: FlowProps) {
  const [query, setQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchTitle[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [selectedTitle, setSelectedTitle] = useState<SearchTitle | null>(null);
  const initialValues = useMemo((): FieldValues => {
    if (selectedTitle) return { "--comick": selectedTitle.slug };
    return {};
  }, [selectedTitle?.slug]);
  const script = tool.scripts.find((item) => item.id === "compare") ?? tool.scripts[0];
  const input = tool.files.find((file) => file.path === "data/comix-imported.json");
  const report = tool.files.find((file) => file.path === "data/comparison.json");
  const csv = tool.files.find((file) => file.path === "data/comparison.csv");
  useEffect(() => {
    const term = query.trim();
    if (term.length < 2) {
      setSearchResults([]);
      setSearchError("");
      setSearching(false);
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setSearching(true);
      setSearchError("");
      try {
        const response = await fetch(`/api/comick/search?q=${encodeURIComponent(term)}`, { signal: controller.signal });
        const payload = await response.json() as { results?: SearchTitle[]; error?: string };
        if (!response.ok) throw new Error(payload.error || `Search failed (HTTP ${response.status})`);
        if (!Array.isArray(payload.results)) throw new Error("ComicK returned an unexpected search response");
        setSearchResults(payload.results);
      } catch (error) {
        if (!controller.signal.aborted) {
          setSearchError(error instanceof Error ? error.message : "ComicK title search failed");
          setSearchResults([]);
        }
      } finally {
        if (!controller.signal.aborted) setSearching(false);
      }
    }, 350);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  if (!script || !input || !report) return <p role="alert">Comparison tool configuration is incomplete.</p>;
  const comixSearchUrl = new URL("https://comix.to/browse");
  comixSearchUrl.searchParams.set("q", query.trim());
  comixSearchUrl.searchParams.set("sort", "relevance:desc");
  return <div className={styles.stack}>
    <Card title="Search titles" description="Search ComicK by title and open Comix’s title search. Select the matching ComicK result, then import the Comix chapter rows below.">
      <Field label="Manga, manhwa, manhua or webtoon title" hint="Enter at least 2 characters. ComicK searches include alternative titles where available.">
        {(id) => <TextInput id={id} value={query} maxLength={100} placeholder="Search title…" onChange={(event) => setQuery(event.target.value)} />}
      </Field>
      {query.trim().length >= 2 && <a className={styles.searchLink} href={comixSearchUrl.toString()} target="_blank" rel="noreferrer"><Search size={14} /> Search Comix <ExternalLink size={13} /></a>}
      {searching && <p className={styles.note}>Searching ComicK…</p>}
      {searchError && <p className={styles.warning} role="alert">{searchError}</p>}
      {!searching && !searchError && query.trim().length >= 2 && searchResults.length === 0 && <p className={styles.empty}>No ComicK titles found for this query.</p>}
      {searchResults.length > 0 && <ul className={styles.searchResults}>
        {searchResults.map((title) => <li key={title.hid}>
          <div><strong>{title.title}</strong><small>{[title.media_type, title.year, title.country, title.alternate_titles.slice(0, 3).join(" · ")].filter(Boolean).join(" · ")}</small></div>
          <div className={styles.searchActions}>
            <Button variant="secondary" onClick={() => setSelectedTitle(title)}>{selectedTitle?.hid === title.hid ? "Selected" : "Use title"}</Button>
            <a href={title.url} target="_blank" rel="noreferrer" aria-label={`Open ${title.title} on ComicK`}><ExternalLink size={14} /></a>
          </div>
        </li>)}
      </ul>}
      {selectedTitle && <p className={styles.note}>Selected ComicK title: <strong>{selectedTitle.title}</strong> ({selectedTitle.slug}). You can still edit the slug before comparing.</p>}
    </Card>
    <ComixChapterImport toolId={tool.id} path={input.path} />
    <ScriptForm toolId={tool.id} group={tool.group} script={script} busy={busy} onStarted={onStarted} initialValues={initialValues} />
    <details className={styles.advancedFiles}>
      <summary>Advanced: edit JSON and report files</summary>
      <FileEditor toolId={tool.id} files={tool.files} refreshKey={refreshKey} />
    </details>
    <ComparisonReport toolId={tool.id} path={report.path} refreshKey={refreshKey} />
    {csv && <p className={styles.note}>A matching CSV report is also saved at <code>{csv.path}</code>.</p>}
  </div>;
}
