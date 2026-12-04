// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { History } from "lucide-react";
import { StatusDot } from "@/components/atoms/StatusDot";
import { clockTime, duration } from "@/lib/format";
import { cn } from "@/lib/cn";
import type { RunStatus, RunSummary } from "@/types/runs";
import styles from "./RecentRuns.module.css";

type Props = {
  runs: RunSummary[];
  activeId: string | null;
  onOpen: (id: string) => void;
};

const statusLabel: Record<RunStatus, string> = {
  running: "Running",
  done: "Done",
  failed: "Failed",
  stopped: "Stopped",
};

export function RecentRuns({ runs, activeId, onOpen }: Props) {
  return (
    <section className={styles.panel} aria-labelledby="recent-runs">
      <div className={styles.header}>
        <h2 id="recent-runs" className={styles.heading}>
          Recent runs
        </h2>
        {runs.length > 0 && <span className={styles.count}>{Math.min(runs.length, 15)}</span>}
      </div>
      {runs.length === 0 ? (
        <div className={styles.empty}>
          <History size={18} aria-hidden />
          <p>Scripts you run land here. Click one to see its output again.</p>
        </div>
      ) : (
        <ol className={styles.list}>
          {runs.slice(0, 15).map((run) => (
            <li key={run.id}>
              <button
                type="button"
                className={cn(styles.item, run.id === activeId && styles.active)}
                aria-current={run.id === activeId ? "true" : undefined}
                onClick={() => onOpen(run.id)}
              >
                <div className={styles.top}>
                  <StatusDot status={run.status} />
                  <span className={styles.name}>{run.title.replace(/^[^:]+:\s*/, "")}</span>
                  <span className={cn(styles.badge, styles[`badge-${run.status}`])}>
                    {statusLabel[run.status]}
                  </span>
                </div>
                {/* The server and browser can format times in different locales. */}
                <div className={styles.meta} suppressHydrationWarning>
                  <span>{clockTime(run.startedAt)}</span>
                  {run.endedAt && <span className={styles.dur}>{duration(run.endedAt - run.startedAt)}</span>}
                </div>
              </button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
