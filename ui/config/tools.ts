// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

import { Bell, BookOpen, Clapperboard, CopyMinus, type LucideIcon, Trash2, Users, Wrench } from "lucide-react";
import type { Tool, ToolGroup } from "@/types/tools";

// Icons are picked here rather than in tool.json so the manifest stays
// about what a tool does, not how the UI draws it.
const icons: Record<string, LucideIcon> = {
  "public/crunchyroll-importer": Clapperboard,
  "public/tvmaze-importer": Clapperboard,
  "public/imdb-importer": Clapperboard,
  "public/jikan-importer": Clapperboard,
  "public/scanlation-coverage": BookOpen,
  "public/character-importer": Users,
  "public/animeplanet-character-importer": Users,
  "public/fandom-character-importer": Users,
  "public/airing-watcher": Bell,
  "public/comick-comix-comparison": BookOpen,
  "admin/mass-deleter": Trash2,
  "admin/duplicate-cleaner": CopyMinus,
};

const comicToolIds = new Set([
  "public/scanlation-coverage",
  "public/character-importer",
  "public/animeplanet-character-importer",
  "public/fandom-character-importer",
  "public/comick-comix-comparison",
]);

export function toolIcon(toolId: string): LucideIcon {
  return icons[toolId] ?? Wrench;
}

export type ToolSectionId = "anime" | "comic" | "admin";

export function toolSection(tool: Tool): ToolSectionId {
  if (tool.group === "admin") return "admin";
  if (comicToolIds.has(tool.id)) return "comic";
  return "anime";
}

export const sections: Array<{ id: ToolSectionId; title: string; note: string; tone: "primary" | "destructive" }> = [
  { id: "anime", title: "Anime", note: "Episode importers & trackers", tone: "primary" },
  { id: "comic", title: "Comic / Manga", note: "Chapters & scanlation tools", tone: "primary" },
  { id: "admin", title: "Admin", note: "Needs a trusted, moderator or admin account", tone: "destructive" },
];

export const groups: Record<ToolGroup, { title: string; note: string; tone: "primary" | "destructive" }> = {
  public: { title: "Public", note: "Works with any account", tone: "primary" },
  admin: { title: "Admin", note: "Needs a trusted, moderator or admin account", tone: "destructive" },
};
