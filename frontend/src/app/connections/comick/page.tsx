"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../../lib/api";

type Status = { configured: boolean; connected: boolean; status: string; profile?: { id?: string; username?: string | null; avatar_url?: string | null };
  granted_scopes?: string[]; expires_at?: string; refresh_available?: boolean; registered_callback: string;
  capabilities: { library_read: boolean; library_write: boolean; anime_episode_create: boolean; manga_chapter_publish: boolean } };
type Operation = { action: string; hid?: string; status: string; at: string; error?: string | null };

export default function ComicKConnectionPage() {
  const [status, setStatus] = useState<Status | null>(null);
  const [lastOperation, setLastOperation] = useState<Operation | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const response = await apiFetch("/api/comick/status");
      if (!response.ok) throw new Error(`Connection check failed (${response.status})`);
      const data = await response.json() as Status; setStatus(data);
      if (data.connected) {
        const operations = await apiFetch("/api/comick/operations?limit=50");
        if (operations.ok) setLastOperation(((await operations.json()).items ?? []).find((item: Operation) => item.status === "confirmed_by_comick" || item.action === "oauth_connect") ?? null);
      }
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load ComicK connection"); }
  }, []);
  useEffect(() => {
    void load();
    const query = new URLSearchParams(window.location.search);
    if (query.get("connected") === "1") setMessage("ComicK authorization completed. Refreshing the connection details…");
    if (query.get("error")) setError(`ComicK connection was not completed (${query.get("error")}). You can try again.`);
    if (query.has("connected") || query.has("error")) window.history.replaceState({}, "", window.location.pathname);
  }, [load]);

  async function connect() {
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await apiFetch("/api/comick/oauth/start", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_library_write: true, request_offline_access: true }) });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Could not connect (${response.status})`);
      window.location.assign(body.authorization_url);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not start ComicK connection"); setBusy(false); }
  }

  async function disconnect() {
    if (!window.confirm("Disconnect ComicK and remove the saved local tokens?")) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await apiFetch("/api/comick/disconnect", { method: "POST" }); const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `Disconnect failed (${response.status})`);
      setMessage(body.revocation === "complete" ? "ComicK confirmed token revocation and CatalogDesk removed the local connection." : "CatalogDesk removed the local tokens; ComicK could not confirm every revocation. Check connected apps in ComicK.");
      await load();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not disconnect ComicK"); }
    finally { setBusy(false); }
  }

  const good = status?.connected && status.status === "connected";
  return <main className="shell"><section className="page">
    <p className="eyebrow">ACCOUNT CONNECTION</p><h1>Connections</h1><p className="intro">Connect once using ComicK's approval screen. CatalogDesk never asks for your ComicK password or session cookie.</p>
    {error && <div className="alert-box error" role="alert">{error}</div>}{message && <div className="alert-box info" role="status">{message}</div>}
    {!status ? <div className="panel muted">Checking ComicK connection…</div> : <section className="panel">
      <div className="queue-row"><div><p className="eyebrow">COMICK</p><h2>{good ? `Connected${status.profile?.username ? ` as ${status.profile.username}` : ""}` : status.connected ? "Connection needs attention" : status.configured ? "Ready to connect" : "App setup needed"}</h2></div><span className={`status-label ${good ? "good" : ""}`}>{status.status.replaceAll("_", " ")}</span></div>
      {!status.configured && <><p className="muted">Register a public/native ComicK app and add its client ID to your local `.env` file.</p><a href="https://comick.dev/docs/register-app" target="_blank" rel="noreferrer">ComicK app registration guide →</a></>}
      {status.connected && <>
        {status.profile?.avatar_url && <img className="profile-avatar" src={status.profile.avatar_url} alt="ComicK profile"/>}
        <p className="muted">Account: {status.profile?.username ?? "ComicK user"}{status.profile?.id ? ` · ${status.profile.id}` : ""}</p>
        <p><strong>Approved permissions</strong><br/><span className="muted">{status.granted_scopes?.join(", ") || "No permissions returned"}</span></p>
        <p><strong>Connection health</strong><br/><span className="muted">Access expires: {status.expires_at ? new Date(status.expires_at).toLocaleString() : "unknown"} · Refresh token: {status.refresh_available ? "available" : "not granted"}</span></p>
        {!status.capabilities.library_write && <div className="alert-box info">This is a read-only connection. Reconnect to request `library:write` before using Add to ComicK.</div>}
        {lastOperation && <p><strong>Last confirmed operation</strong><br/><span className="muted">{lastOperation.action} · {lastOperation.at ? new Date(lastOperation.at).toLocaleString() : ""}</span></p>}
      </>}
      <div className="workflow-actions">
        {!status.connected || status.status !== "connected" || !status.capabilities.library_write
          ? <button className="action" type="button" disabled={busy || !status.configured} onClick={() => void connect()}>{busy ? "Opening ComicK…" : status.connected ? "Reconnect with library access" : "Connect ComicK"}</button>
          : <Link className="action inline-action" href="/add">Add to ComicK →</Link>}
        {status.connected && <button className="danger-button" type="button" disabled={busy} onClick={() => void disconnect()}>Disconnect</button>}
        <button className="secondary-button" type="button" onClick={() => void load()}>Refresh status</button>
      </div>
      <p className="muted">Registered callback: <code>{status.registered_callback}</code></p>
    </section>}
    <section className="panel"><p className="eyebrow">WHAT CATALOGDESK CAN DO</p><h2>Available ComicK actions</h2>
      <div className="queue-row"><span>Search ComicK titles and read your manga/anime library</span><span className="status-label">library:read</span></div>
      <div className="queue-row"><span>Add a title to your library; update status, progress or rating</span><span className="status-label">library:write</span></div>
      <div className="queue-row"><span>Create anime episodes</span><span className="status-label bad">Not enabled</span></div>
      <div className="queue-row"><span>Publish manga chapters</span><span className="status-label bad">Unsupported</span></div>
      <p className="muted">The public ComicK docs describe an episode-creation permission but do not publish a request schema. No documented chapter-create endpoint is available in the reviewed API. Local CatalogDesk records remain separate.</p>
    </section>
    <footer>CATALOGDESK <span>·</span> TOKENS STAY ON THIS PC</footer>
  </section></main>;
}
