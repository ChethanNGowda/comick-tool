// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

import fs from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { parseEpisodes, readEpisode, writeEpisode } from "@/features/steps/parse";
import { rejectRemote } from "@/lib/server/guard";
import { resolveToolFile, resolveToolImage } from "@/lib/server/tools";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const IMPORTERS = [
  { id: "public/crunchyroll-importer", label: "Crunchyroll Importer" },
  { id: "public/tvmaze-importer", label: "TVmaze Importer" },
  { id: "public/imdb-importer", label: "IMDb Importer" },
  { id: "public/jikan-importer", label: "Jikan (MAL) Importer" },
  { id: "public/kitsu-importer", label: "Kitsu Importer" },
] as const;

const TARGET_TOOLS = new Set<string>([
  ...IMPORTERS.map((item) => item.id),
  "admin/episode-fixer",
]);

function isImporter(id: string): boolean {
  return IMPORTERS.some((item) => item.id === id);
}

function isTargetTool(id: string): boolean {
  return TARGET_TOOLS.has(id);
}

function normNumber(value: string): string {
  const trimmed = value.trim();
  const n = Number(trimmed);
  return trimmed && Number.isFinite(n) ? String(n) : trimmed;
}

export async function GET(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const targetTool = new URL(req.url).searchParams.get("tool") ?? "";
  if (!isTargetTool(targetTool)) {
    return NextResponse.json({ error: "Unknown importer tool" }, { status: 400 });
  }

  const sources: Array<{ id: string; label: string; count: number }> = [];
  for (const item of IMPORTERS) {
    if (item.id === targetTool) continue;
    const output = resolveToolFile(item.id, "data/output.txt");
    if (!output) continue;
    try {
      const content = await fs.readFile(output, "utf-8");
      const count = parseEpisodes(content).length;
      if (count > 0) sources.push({ id: item.id, label: item.label, count });
    } catch {
      // Source has no formatted output yet.
    }
  }
  return NextResponse.json({ sources });
}

export async function POST(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const body = (await req.json().catch(() => null)) as {
    targetTool?: string;
    sourceTool?: string;
    preferSourceTitles?: boolean;
  } | null;

  const targetTool = body?.targetTool ?? "";
  const sourceTool = body?.sourceTool ?? "";
  const preferSourceTitles = body?.preferSourceTitles === true;

  if (!isTargetTool(targetTool) || !isImporter(sourceTool) || targetTool === sourceTool) {
    return NextResponse.json({ error: "Choose a different importer to merge from" }, { status: 400 });
  }

  const targetPath = resolveToolFile(targetTool, "data/output.txt");
  const sourcePath = resolveToolFile(sourceTool, "data/output.txt");
  if (!targetPath || !sourcePath) {
    return NextResponse.json({ error: "Could not locate output.txt for one of the importers" }, { status: 404 });
  }

  let targetText: string;
  let sourceText: string;
  try {
    targetText = await fs.readFile(targetPath, "utf-8");
    sourceText = await fs.readFile(sourcePath, "utf-8");
  } catch {
    return NextResponse.json({ error: "Both importers need formatted episodes in output.txt before merging" }, { status: 404 });
  }

  const targetRows = parseEpisodes(targetText);
  const sourceRows = parseEpisodes(sourceText);
  const sourceByNumber = new Map<string, number>();
  for (const row of sourceRows) {
    const key = normNumber(row.number);
    if (!sourceByNumber.has(key)) sourceByNumber.set(key, row.index);
  }

  let matched = 0;
  let updated = 0;
  let filledTitles = 0;
  let filledDescriptions = 0;
  let filledAired = 0;
  let filledDuration = 0;
  let copiedImages = 0;
  let nextText = targetText;

  for (let i = 0; i < targetRows.length; i++) {
    const row = targetRows[i];
    const sourceIdx = sourceByNumber.get(normNumber(row.number));
    if (sourceIdx === undefined) continue;
    matched++;

    const targetDetails = readEpisode(nextText, i);
    const sourceDetails = readEpisode(sourceText, sourceIdx);
    if (!targetDetails || !sourceDetails) continue;
    let changed = false;

    const titleMap = new Map(targetDetails.titles.map((t) => [t.language.toLowerCase(), t]));
    for (const st of sourceDetails.titles) {
      const val = st.value.trim();
      if (!val) continue;
      const existing = titleMap.get(st.language.toLowerCase());
      if (!existing) {
        targetDetails.titles.push({ language: st.language, value: val });
        titleMap.set(st.language.toLowerCase(), targetDetails.titles[targetDetails.titles.length - 1]);
        filledTitles++;
        changed = true;
      } else if (!existing.value.trim() || (preferSourceTitles && existing.value.trim() !== val)) {
        existing.value = val;
        filledTitles++;
        changed = true;
      }
    }

    if (!targetDetails.aired.trim() && sourceDetails.aired.trim()) {
      targetDetails.aired = sourceDetails.aired.trim();
      filledAired++;
      changed = true;
    }

    if (!targetDetails.description.trim() && sourceDetails.description.trim()) {
      targetDetails.description = sourceDetails.description.trim();
      filledDescriptions++;
      changed = true;
    }

    const targetIsEstimate = targetDetails.extra.some(
      (e) => e.key.toLowerCase() === "runtime source" && e.value.toLowerCase().includes("estimate"),
    );
    const sourceIsEstimate = sourceDetails.extra.some(
      (e) => e.key.toLowerCase() === "runtime source" && e.value.toLowerCase().includes("estimate"),
    );
    if (sourceDetails.duration.trim() && (!targetDetails.duration.trim() || (targetIsEstimate && !sourceIsEstimate))) {
      targetDetails.duration = sourceDetails.duration.trim();
      if (targetIsEstimate && !sourceIsEstimate) {
        targetDetails.extra = targetDetails.extra.filter((e) => e.key.toLowerCase() !== "runtime source");
      }
      filledDuration++;
      changed = true;
    }

    const targetPreview = targetDetails.preview.trim();
    const sourcePreview = sourceDetails.preview.trim();
    const targetIsRemote = /^https?:\/\//i.test(targetPreview);
    if (sourcePreview && (!targetPreview || (targetIsRemote && sourcePreview.startsWith("images/")))) {
      if (sourcePreview.startsWith("images/")) {
        const srcImg = resolveToolImage(sourceTool, `data/${sourcePreview}`);
        if (srcImg) {
          const ext = path.extname(srcImg.full).toLowerCase() || ".jpg";
          const destRel = `images/episode-${i + 1}${ext}`;
          const destImg = resolveToolImage(targetTool, `data/${destRel}`);
          if (destImg) {
            try {
              const bytes = await fs.readFile(srcImg.full);
              await fs.mkdir(path.dirname(destImg.full), { recursive: true });
              await fs.writeFile(destImg.full, bytes);
              targetDetails.preview = destRel;
              copiedImages++;
              changed = true;
            } catch {
              // Ignore unreadable source image.
            }
          }
        }
      } else if (!targetPreview) {
        targetDetails.preview = sourcePreview;
        changed = true;
      }
    }

    if (changed) {
      nextText = writeEpisode(nextText, i, targetDetails);
      updated++;
    }
  }

  if (updated > 0) {
    await fs.writeFile(targetPath, nextText, "utf-8");
  }

  return NextResponse.json({
    ok: true,
    matched,
    updated,
    filledTitles,
    filledDescriptions,
    filledAired,
    filledDuration,
    copiedImages,
  });
}
