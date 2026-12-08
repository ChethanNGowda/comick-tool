// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

import type { CSSProperties } from "react";
import Link from "next/link";
import { ArrowRight, Settings } from "lucide-react";
import { TopBar } from "@/components/organisms/TopBar";
import { AppShell } from "@/components/templates/AppShell";
import { site } from "@/config/site";
import { groups, sections, toolIcon, toolSection } from "@/config/tools";
import { AccountCard } from "@/features/account/AccountCard";
import { AdminLockMark } from "@/features/account/AdminLockMark";
import { Onboarding } from "@/features/settings/Onboarding";
import { ToolNav } from "@/features/tools/components/ToolNav";
import { cn } from "@/lib/cn";
import type { ChangelogSection } from "@/lib/server/repo";
import type { Tool } from "@/types/tools";
import { Changelog } from "./components/Changelog";
import { ContributionCalendar } from "./components/ContributionCalendar";
import { DailyBars } from "./components/DailyBars";
import styles from "./HomePage.module.css";

type Props = {
  tools: Tool[];
  version: string;
  runCount: number;
  commitCount: number | null;
  days: Record<string, number> | null;
  changelog: ChangelogSection[] | null;
  /** yyyy-mm-dd on the server, so the charts and the client agree. */
  today: string;
};

const order = (i: number) => ({ "--i": i }) as CSSProperties;

export function HomePage({ tools, version, runCount, commitCount, days, changelog, today }: Props) {
  const stats = [
    { label: "Tools", value: tools.length.toLocaleString("en-US") },
    { label: "Runs", value: runCount.toLocaleString("en-US") },
    { label: "Commits", value: commitCount === null ? "—" : commitCount.toLocaleString("en-US") },
    { label: "Version", value: `v${version}` },
  ];

  return (
    <AppShell
      header={
        <TopBar
          wordmark={site.wordmark}
          subtitle={site.tagline}
          middle={
            <>
              <a href="#tools" className={styles.navLink}>
                Tools
              </a>
              <a href="#activity" className={styles.navLink}>
                Activity
              </a>
              <a href="#changelog" className={styles.navLink}>
                Changelog
              </a>
            </>
          }
          end={null}
        />
      }
      sidebar={<ToolNav tools={tools} active="home" />}
    >
      <div className={styles.page}>
        <section className={cn(styles.hero, styles.reveal)} style={order(0)}>
          <div className={styles.intro}>
            <span className={styles.eyebrow}>LOCAL WORKSPACE · V{version}</span>
            <h1 className={styles.title}>ComicK Studio</h1>
            <p className={styles.lead}>
              Bulk importers, character tools, and moderation utilities run directly on your machine with your own ComicK session cookie.
            </p>
            <div className={styles.actions}>
              <Link href="/tools" className={cn(styles.button, styles.primaryButton)}>
                Open Workbench <ArrowRight size={15} aria-hidden className={styles.nudge} />
              </Link>
              <Link href="/settings" className={styles.button}>
                <Settings size={15} aria-hidden /> Settings & Cookie
              </Link>
            </div>
          </div>

          <div className={styles.heroSide}>
            <AccountCard />
            <dl className={styles.stats}>
              {stats.map((s) => (
                <div key={s.label} className={styles.stat}>
                  <dt>{s.label}</dt>
                  <dd>{s.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <Onboarding />

        <div id="tools" className={styles.directory}>
          {sections.map((section, idx) => {
            const list = tools.filter((t) => toolSection(t) === section.id);
            if (!list.length) return null;
            return (
              <section key={section.id} className={cn(styles.section, styles.reveal)} style={order(idx + 1)} aria-labelledby={`tools-${section.id}`}>
                <div className={styles.sectionHeader}>
                  <span className={styles.sectionIndex}>0{idx + 1}</span>
                  <h2 id={`tools-${section.id}`} className={styles.heading}>
                    {section.title}
                  </h2>
                  <span className={styles.sectionNote}>{section.note}</span>
                </div>
                <ul className={styles.tools}>
                  {list.map((tool) => {
                    const Icon = toolIcon(tool.id);
                    const group = groups[tool.group];
                    return (
                      <li key={tool.id}>
                        <Link href={`/tools/${tool.id}`} className={styles.tool}>
                          <span className={cn(styles.toolIcon, styles[`tone-${group.tone}`])} aria-hidden>
                            <Icon size={18} />
                          </span>
                          <span className={styles.toolText}>
                            <span className={styles.toolName}>{tool.name}</span>
                            <span className={styles.toolSummary}>{tool.summary}</span>
                            {tool.group === "admin" && <AdminLockMark />}
                          </span>
                          <ArrowRight size={15} aria-hidden className={styles.toolArrow} />
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </div>

        {days && (
          <section id="activity" className={cn(styles.section, styles.reveal)} style={order(4)} aria-labelledby="activity-heading">
            <div className={styles.sectionHeader}>
              <span className={styles.sectionIndex}>04</span>
              <h2 id="activity-heading" className={styles.heading}>
                Activity
              </h2>
            </div>
            <div className={styles.charts}>
              <div className={styles.panel}>
                <h3 className={styles.panelTitle}>Commits over the last year</h3>
                <ContributionCalendar days={days} today={today} />
              </div>
              <div className={styles.panel}>
                <h3 className={styles.panelTitle}>Commits a day, last 30 days</h3>
                <DailyBars days={days} today={today} />
              </div>
            </div>
          </section>
        )}

        {changelog && changelog.length > 0 && (
          <section id="changelog" className={cn(styles.section, styles.reveal)} style={order(5)} aria-labelledby="changelog-heading">
            <div className={styles.sectionHeader}>
              <span className={styles.sectionIndex}>05</span>
              <h2 id="changelog-heading" className={styles.heading}>
                Changelog
              </h2>
            </div>
            <Changelog releases={changelog} />
          </section>
        )}

        <footer className={styles.footer}>
          <span>
            ComicK Tools v{version}. Free software under the{" "}
            <a href="https://www.gnu.org/licenses/gpl-3.0.html" target="_blank" rel="noreferrer">
              GNU GPL v3
            </a>
            .
          </span>
        </footer>
      </div>
    </AppShell>
  );
}
