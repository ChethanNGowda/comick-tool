// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useState } from "react";
import Link from "next/link";
import { House, Search, Settings, X } from "lucide-react";
import { NavItem } from "@/components/molecules/NavItem";
import { Sidebar, SidebarList, SidebarSection } from "@/components/organisms/Sidebar";
import { groups, sections, toolIcon, toolSection } from "@/config/tools";
import { adminLocked, useAccount } from "@/features/account/useAccount";
import { cn } from "@/lib/cn";
import type { Tool } from "@/types/tools";
import styles from "./ToolNav.module.css";

const legal = [
  { href: "/legal/terms", label: "Terms" },
  { href: "/legal/privacy", label: "Privacy" },
  { href: "/legal/packages", label: "Open source" },
];

type CategoryFilter = "all" | "anime" | "comic" | "admin";

const categoryTabs: { id: CategoryFilter; label: string }[] = [
  { id: "all", label: "All" },
  { id: "anime", label: "Anime" },
  { id: "comic", label: "Manga" },
  { id: "admin", label: "Admin" },
];

type Props = {
  tools: Tool[];
  active: string;
  onSelectTool?: (toolId: string) => void;
};

/** Left tool dock with search, category tabs, and indexed sections. */
export function ToolNav({ tools, active, onSelectTool }: Props) {
  const { data: account } = useAccount();
  const locked = adminLocked(account);
  const [filter, setFilter] = useState("");
  const [category, setCategory] = useState<CategoryFilter>("all");
  const needle = filter.trim().toLowerCase();

  const filteredTools = tools.filter((t) => {
    if (category !== "all" && toolSection(t) !== category) return false;
    if (!needle) return true;
    return t.name.toLowerCase().includes(needle) || t.summary.toLowerCase().includes(needle);
  });

  return (
    <Sidebar
      label="Tool Dock"
      footer={
        <nav className={styles.legal} aria-label="Legal">
          {legal.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className={cn(styles.legalLink, active === l.href.slice(1) && styles.legalCurrent)}
              aria-current={active === l.href.slice(1) ? "page" : undefined}
            >
              {l.label}
            </Link>
          ))}
        </nav>
      }
    >
      <div className={styles.controls}>
        <div className={styles.searchBox}>
          <Search size={13} aria-hidden className={styles.searchIcon} />
          <input
            type="search"
            aria-label="Filter tools"
            placeholder="Filter tools…"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className={styles.searchInput}
          />
          {filter && (
            <button type="button" aria-label="Clear tool filter" className={styles.searchClear} onClick={() => setFilter("")}>
              <X size={12} aria-hidden />
            </button>
          )}
        </div>

        <div className={styles.tabs} role="tablist" aria-label="Filter by category">
          {categoryTabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={category === tab.id}
              className={cn(styles.tab, category === tab.id && styles.tabActive)}
              onClick={() => setCategory(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      <SidebarList>
        <li>
          <NavItem icon={House} label="Overview" tone="neutral" href="/" active={active === "home"} />
        </li>
        <li>
          <NavItem icon={Settings} label="Settings" tone="neutral" href="/settings" active={active === "settings"} />
        </li>
      </SidebarList>

      {(needle || category !== "all") && filteredTools.length === 0 ? (
        <p className={styles.noMatch}>No tools match your filter.</p>
      ) : (
        sections.map((section, idx) => {
          const list = filteredTools.filter((t) => toolSection(t) === section.id);
          if (!list.length) return null;
          const indexLabel = `0${idx + 1} · ${section.title} (${list.length})`;
          return (
            <SidebarSection key={section.id} title={indexLabel} note={section.note}>
              {list.map((t) => (
                <li key={t.id}>
                  <NavItem
                    icon={toolIcon(t.id)}
                    label={t.name}
                    tone={groups[t.group].tone}
                    href={`/tools/${t.id}`}
                    active={t.id === active}
                    locked={locked && t.group === "admin" ? "not available for your account" : undefined}
                    onSelect={onSelectTool ? () => onSelectTool(t.id) : undefined}
                  />
                </li>
              ))}
            </SidebarSection>
          );
        })
      )}
    </Sidebar>
  );
}
