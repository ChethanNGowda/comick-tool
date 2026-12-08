// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Search } from "lucide-react";
import { Kbd } from "@/components/atoms/Kbd";
import { LogoMark } from "@/components/atoms/LogoMark";
import { cn } from "@/lib/cn";
import styles from "./TopBar.module.css";

type Props = {
  /** The name, split so the second part can carry the accent. */
  wordmark: { lead: string; accent: string };
  subtitle: string;
  /** Pages without the search palette leave this out, and show `middle` instead. */
  search?: { label: string; keys: readonly string[]; onOpen: () => void };
  /** What sits in the centre column when there's no search, like page links. */
  middle?: ReactNode;
  end?: ReactNode;
};

const primaryNav = [
  { href: "/", label: "Overview", match: (p: string) => p === "/" },
  { href: "/tools", label: "Workbench", match: (p: string) => p.startsWith("/tools") },
  { href: "/settings", label: "Settings", match: (p: string) => p.startsWith("/settings") },
  { href: "/legal", label: "Legal", match: (p: string) => p.startsWith("/legal") },
];

export function TopBar({ wordmark, subtitle, search, middle, end }: Props) {
  const pathname = usePathname() || "/";

  return (
    <header className={styles.bar}>
      <div className={styles.left}>
        <Link href="/" className={styles.brand} aria-label={`${wordmark.lead} ${wordmark.accent}, home`}>
          <LogoMark size={26} className={styles.logo} />
          <span className={styles.names}>
            <span className={styles.title}>
              {wordmark.lead} <span className={styles.accent}>{wordmark.accent}</span>
            </span>
            <span className={styles.subtitle}>{subtitle}</span>
          </span>
        </Link>

        <nav className={styles.nav} aria-label="Primary">
          {primaryNav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={cn(styles.navTab, item.match(pathname) && styles.navTabActive)}
              aria-current={item.match(pathname) ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </div>

      <div className={styles.center}>
        {search ? (
          <button type="button" className={styles.search} onClick={search.onOpen}>
            <Search size={15} aria-hidden />
            <span className={styles.searchLabel}>{search.label}</span>
            <Kbd keys={search.keys} />
          </button>
        ) : (
          <nav className={styles.middle}>{middle}</nav>
        )}
      </div>

      <div className={styles.end}>
        {end}
        <span className={styles.envBadge}>LOCAL STUDIO</span>
      </div>
    </header>
  );
}
