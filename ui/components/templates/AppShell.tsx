// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

import type { ReactNode } from "react";
import Link from "next/link";
import styles from "./AppShell.module.css";
import { ShellSidebar } from "./ShellSidebar";

type Props = {
  header: ReactNode;
  sidebar: ReactNode;
  aside?: ReactNode;
  children: ReactNode;
};

/** Studio layout: sticky masthead, left tool dock, main workspace, right inspector, bottom status bar. */
export function AppShell({ header, sidebar, aside, children }: Props) {
  return (
    <div className={styles.shell}>
      {header}
      <div className={styles.body} data-aside={aside ? "true" : "false"}>
        <ShellSidebar>{sidebar}</ShellSidebar>
        <main className={styles.main}>{children}</main>
        {aside && <aside className={styles.aside}>{aside}</aside>}
      </div>
      <footer className={styles.bottomBar}>
        <div className={styles.bottomInner}>
          <div className={styles.bottomGroup}>
            <span className={styles.bottomBrand}>ComicK Tools</span>
            <span className={styles.bottomSep}>·</span>
            <span>Local workspace only</span>
          </div>
          <nav className={styles.bottomLinks} aria-label="Footer">
            <Link href="/">Overview</Link>
            <Link href="/tools">Workbench</Link>
            <Link href="/settings">Settings</Link>
            <Link href="/legal/terms">Terms</Link>
            <Link href="/legal/privacy">Privacy</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
