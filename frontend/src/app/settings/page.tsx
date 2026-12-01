"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";

type LocalStatus = { database?: string; worker?: { status?: string }; job_queue?: Record<string, number>;
  storage?: { bytes?: number; limit_gb?: number }; last_backup?: number | null };

export default function SettingsPage() {
  const [local, setLocal] = useState<LocalStatus | null>(null);
  const [connection, setConnection] = useState<{ configured?: boolean; connected?: boolean; status?: string } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const refresh = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const [localResponse, connectionResponse] = await Promise.all([apiFetch("/api/local/status"), apiFetch("/api/comick/status")]);
      if (!localResponse.ok || !connectionResponse.ok) throw new Error("Could not read local application status.");
      const [localData, connectionData] = await Promise.all([localResponse.json(), connectionResponse.json()]);
      setLocal(localData); setConnection(connectionData);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Settings are unavailable"); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  return <main className="shell"><section className="page">
    <p className="eyebrow">YOUR LOCAL APP</p><h1>Settings</h1><p className="intro">CatalogDesk runs on this PC. Your catalog and ComicK tokens are stored locally.</p>
    {error && <div className="alert-box error" role="alert">{error}</div>}
    <section className="panel"><div className="queue-row"><div><p className="eyebrow">APPLICATION STATUS</p><h2>Local services</h2></div><button className="secondary-button" disabled={loading} onClick={() => void refresh()}>{loading ? "Checking…" : "Refresh"}</button></div>
      <div className="queue-row"><span>Database</span><span className="status-label">{local?.database ?? "Checking"}</span></div>
      <div className="queue-row"><span>Background worker</span><span className="status-label">{local?.worker?.status ?? "Checking"}</span></div>
      <div className="queue-row"><span>Waiting / running jobs</span><span className="status-label">{local?.job_queue?.pending ?? 0} / {local?.job_queue?.running ?? 0}</span></div>
      <div className="queue-row"><span>Local storage</span><span className="status-label">{((local?.storage?.bytes ?? 0) / (1024 * 1024)).toFixed(1)} MB used · {local?.storage?.limit_gb ?? "—"} GB limit</span></div>
      <div className="queue-row"><span>Latest backup</span><span className="status-label">{local?.last_backup ? new Date(local.last_backup * 1000).toLocaleString() : "None recorded"}</span></div>
    </section>
    <section className="panel"><p className="eyebrow">PROVIDER CONNECTION</p><h2>ComicK</h2><p className="muted">Status: {connection?.status ?? "Checking"}</p><Link href="/connections/comick">Manage ComicK connection →</Link></section>
    <section className="panel"><p className="eyebrow">LOCAL CONFIGURATION</p><h2>Change connection settings</h2>
      <p className="muted">ComicK's registered client ID is stored in the project `.env` file. Restart CatalogDesk after changing it. No provider password or browser cookie is used.</p>
      <p><code>COMICK_CLIENT_ID</code> · Configured: <strong>{connection?.configured ? "Yes" : "No"}</strong></p>
      <p><code>COMICK_REDIRECT_URI</code> · <span className="muted">Must exactly match the callback registered with ComicK.</span></p>
      <p className="muted">PowerShell: <code>.\scripts\windows\stop.ps1</code>, then <code>.\scripts\windows\start.ps1</code>. Keep both services bound to 127.0.0.1.</p>
    </section>
    <footer>CATALOGDESK <span>·</span> LOCAL SETTINGS</footer>
  </section></main>;
}
