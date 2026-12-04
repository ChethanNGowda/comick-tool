// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useState } from "react";
import Link from "next/link";
import { House, Search, Settings, X } from "lucide-react";
import { NavItem } from "@/components/molecules/NavItem";
import { Sidebar, SidebarList, SidebarSection } from "@/components/organisms/Sidebar";
import { groups, toolIcon } from "@/config/tools";
import { adminLocked, useAccount } from "@/features/account/useAccount";
import { cn } from "@/lib/cn";
import type { Tool, ToolGroup } from "@/types/tools";
import styles from "./ToolNav.module.css";

const legal = [
  { href: "/legal/terms", label: "Terms" },
  { href: "/legal/privacy", label: "Privacy" },
  { href: "/legal/packages", label: "Open source" },
];

type Props = {
  tools: Tool[];
  /** "home" on the homepage, "legal/terms" and so on for legal pages, otherwise the open tool's id. */
  active: string;
  /** The workbench switches tools in place. Left out, the links navigate. */
  onSelectTool?: (toolId: string) => void;
};

const order: ToolGroup[] = ["public", "admin"];

/** The left sidebar, the same on the homepage and every tool. */
export function ToolNav({ tools, active, onSelectTool }: Props) {
  const { data: account } = useAccount();
  const locked = adminLocked(account);
  const [filter, setFilter] = useState("");
  const needle = filter.trim().toLowerCase();
  const filteredTools = needle
    ? tools.filter((t) => t.name.toLowerCase().includes(needle) || t.summary.toLowerCase().includes(needle))
    : tools;

  return (
    <Sidebar
      label="Pages"
      footer={
        <>
          <nav className={styles.legal} aria-label="Legal">
            {legal.map((l) => (
              <Link key={l.href} href={l.href} className={cn(styles.legalLink, active === l.href.slice(1) && styles.legalCurrent)} aria-current={active === l.href.slice(1) ? "page" : undefined}>
                {l.label}
              </Link>
            ))}
          </nav>
        </>
      }
    >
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

      <SidebarList>
        <li>
          <NavItem icon={House} label="Home" tone="neutral" href="/" active={active === "home"} />
        </li>
        <li>
          <NavItem icon={Settings} label="Settings" tone="neutral" href="/settings" active={active === "settings"} />
        </li>
      </SidebarList>
      {needle && filteredTools.length === 0 ? (
        <p className={styles.noMatch}>No tools match &ldquo;{filter.trim()}&rdquo;.</p>
      ) : (
        order.map((group) => {
          const list = filteredTools.filter((t) => t.group === group);
          if (!list.length) return null;
          return (
            <SidebarSection key={group} title={groups[group].title} note={groups[group].note}>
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
