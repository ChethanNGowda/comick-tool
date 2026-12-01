"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";

type Snapshot = { series?: number; chapters?: number; episodes?: number };
type Connection = { configured?: boolean; connected?: boolean; status?: string; profile?: { username?: string | null } };

export default function Home() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    Promise.all([apiFetch("/api/dashboard"), apiFetch("/api/comick/status")]).then(async ([stats, comick]) => {
      if (!stats.ok || !comick.ok) throw new Error("CatalogDesk could not load its local status.");
      const [summary, account] = await Promise.all([stats.json(), comick.json()]);
      setSnapshot(summary); setConnection(account);
    }).catch(reason => setError(reason instanceof Error ? reason.message : "Local status is unavailable."));
  }, []);
  return <main className="shell">
    <section className="home-hero">
      <div><p className="eyebrow">YOUR MANGA, COMICS &amp; ANIME</p>
        <h1>Add to your ComicK library,<br/><em>one simple step at a time.</em></h1>
        <p className="intro">Find a title, choose what to update, review it, and let CatalogDesk work through the queue. Your local catalog stays separate.</p>
        <div className="home-actions"><Link className="action inline-action" href="/add">Add to ComicK</Link><Link className="secondary-button" href="/catalog">Open local catalog</Link></div>
      </div>
      <aside className="home-sidecard">
        <p className="eyebrow">COMICK CONNECTION</p>
        <h2>{connection?.connected ? `Connected${connection.profile?.username ? ` as ${connection.profile.username}` : ""}` : connection?.configured ? "Ready to connect" : "Set up connection"}</h2>
        <p className="muted">{connection?.connected ? `Permissions: ${(connection as Connection & { granted_scopes?: string[] }).granted_scopes?.join(", ") || "not available"}` : "Connect your ComicK account to manage your manga and anime library."}</p>
        {error && <p className="muted" role="alert">{error}</p>}
        <Link href="/connections/comick">{connection?.connected ? "Connection details" : "Connect ComicK"} →</Link>
      </aside>
    </section>
    <section aria-label="Catalog totals" className="stats-grid">
      {[["Series", snapshot?.series, "/catalog"], ["Chapters", snapshot?.chapters, "/chapters"], ["Episodes", snapshot?.episodes, "/anime"], ["Import queue", "View", "/imports"]].map(([label, value, href]) =>
        <Link className="stat-card" href={String(href)} key={String(label)}><strong>{value ?? "—"}</strong><span>{label}</span></Link>)}
    </section>
    <section className="choice-grid" aria-label="Catalog sections">
      <Link className="choice-card" href="/manga"><strong>Manga &amp; Comics</strong><small>Browse and organize your local manga and comic records.</small></Link>
      <Link className="choice-card" href="/anime"><strong>Anime &amp; Episodes</strong><small>Browse series, seasons and episode records.</small></Link>
      <Link className="choice-card" href="/missing"><strong>Missing content</strong><small>Review gaps in your local catalog.</small></Link>
      <Link className="choice-card" href="/history"><strong>History</strong><small>See changes and completed operations.</small></Link>
    </section>
    <footer>CATALOGDESK <span>·</span> RUNNING LOCALLY</footer>
  </main>;
}
