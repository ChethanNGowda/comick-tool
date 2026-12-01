"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  ["Dashboard", "/"],
  ["Discovery", "/search"],
  ["Manga & Manhwa", "/manga"],
  ["Comics & Webtoons", "/comics"],
  ["Anime & Episodes", "/anime"],
  ["Chapters", "/chapters"],
  ["Missing Content", "/missing"],
  ["Scan Completeness", "/scan"],
  ["Duplicates", "/duplicates"],
  ["Sources", "/sources"],
  ["Import Queue", "/imports"],
  ["History", "/history"],
  ["Settings", "/settings"],
] as const;

export function AppHeader() {
  const pathname = usePathname();
  return <header className="app-topbar">
    <Link className="brand" href="/"><span className="mark">C</span><span>CatalogDesk</span></Link>
    <nav aria-label="Main navigation" className="primary-nav">
      {links.map(([label, href]) => <Link key={href} href={href}
        className={pathname === href ? "active" : ""}
        aria-current={pathname === href ? "page" : undefined}>{label}</Link>)}
    </nav>
    <span className="local-pill"><span/>LOCAL</span>
  </header>;
}
