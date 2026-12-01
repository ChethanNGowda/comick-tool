"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type SourceStatus = {
  provider: string;
  status: string;
  authentication_details: string;
  rate_limit_policy: string;
  bulk_enabled: boolean;
  graphql_enabled: boolean;
  reason: string | null;
  attribution: string;
  last_successful_request: string | null;
  last_failed_request: string | null;
  returned_record_count: number;
  coverage_status: string;
  pagination_status: string;
  field_coverage?: Record<string, string>;
};
type ComicKStatus = { configured: boolean; connected: boolean; status: string; granted_scopes?: string[]; capabilities?: { library_read: boolean; library_write: boolean; anime_episode_create: boolean; manga_chapter_publish: boolean }; catalog_search?: { status?: string; coverage_status?: string; pagination_status?: string; returned_record_count?: number; last_successful_request?: string | null; last_failed_request?: string | null } };


export default function SourcesPage() {
  const [source, setSource] = useState<SourceStatus | null>(null);
  const [comick, setComick] = useState<ComicKStatus | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    apiFetch("/api/sources/imdb")
      .then(async (response) => {
        if (!response.ok) throw new Error(`API returned ${response.status}`);
        return response.json();
      })
      .then(setSource)
      .catch((reason: Error) => setError(reason.message));
    apiFetch("/api/comick/status").then(async response => {
      if (!response.ok) throw new Error(`API returned ${response.status}`);
      return response.json();
    }).then(setComick).catch((reason: Error) => setError(reason.message));
  }, []);

  return <main className="shell"><header><a className="brand" href="/"><span className="mark">C</span><span>CatalogDesk</span></a><nav><a href="/search">Search</a><a href="/connections/comick">Connections</a><a href="/sources">Sources</a></nav><span className="private">PRIVATE CATALOG</span></header>
    <section className="page"><p className="eyebrow">SOURCE MONITORING</p><h1>Connected sources</h1><p className="intro">Check connector readiness, coverage and last import state.</p>
      {error && <div className="panel"><strong>Source status unavailable</strong><p className="muted">{error}. Start the API and its required services to load monitoring data.</p></div>}
      {!source && !error && <div className="panel muted">Loading source status…</div>}
      <article className="panel"><div><span className="badge">{(comick?.status ?? "checking").toUpperCase()}</span><strong>ComicK</strong></div>
        <p className="muted">Official OAuth Library API · {comick?.granted_scopes?.join(", ") ?? "not connected"}</p>
        <p className="muted">Library: {comick?.capabilities?.library_read ? "read enabled" : "read unavailable"} · Library writes: {comick?.capabilities?.library_write ? "enabled" : "not granted"} · Anime episode creation: disabled · Chapter publishing: unsupported</p>
        <p className="muted">Catalog search: {comick?.catalog_search?.status ?? "not checked"} · Last successful search: {comick?.catalog_search?.last_successful_request ?? "Not checked"} · Last failed search: {comick?.catalog_search?.last_failed_request ?? "None recorded"} · Search coverage: {comick?.catalog_search?.coverage_status ?? "unknown"}</p>
        <a href="/connections/comick">Manage ComicK connection and synchronization →</a>
      </article>
      {source && <article className="panel"><div><span className="badge">{source.status.toUpperCase()}</span><strong>{source.provider}</strong></div>
        <p className="muted">Bulk datasets: {source.bulk_enabled ? "enabled" : "disabled"} · GraphQL API: {source.graphql_enabled ? "enabled" : "disabled"}</p>
        <p className="muted">Provider access: {source.authentication_details}</p>
        <p className="muted">Rate limits: {source.rate_limit_policy}</p>
        {source.reason && <p className="muted">{source.reason}</p>}
        <p className="muted">Last successful import: {source.last_successful_request ?? "Not checked"}<br/>Last failure: {source.last_failed_request ?? "None recorded"}<br/>Records: {source.returned_record_count} · Coverage: {source.coverage_status} · Pagination: {source.pagination_status}</p>
        {source.field_coverage && <p className="muted">Field coverage: {Object.entries(source.field_coverage).map(([field, coverage]) => `${field}: ${coverage}`).join(" · ")}</p>}
        <div className="panel"><strong>IMDb attribution</strong><pre className="muted">{source.attribution}</pre></div>
        <p className="muted">Bulk mode requires a confirmed individual personal-use exception and a private, single-owner catalog. GraphQL mode requires a licensed AWS Data Exchange subscription.</p>
      </article>}
    </section><footer>CATALOGDESK <span>·</span> PRIVATE BY DESIGN</footer></main>;
}
