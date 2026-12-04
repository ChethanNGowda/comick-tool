// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useEffect, useMemo, useState } from "react";
import { FileText, GitMerge, ImageOff, Pencil, Search } from "lucide-react";
import { Button } from "@/components/atoms/Button";
import { Skeleton } from "@/components/atoms/Skeleton";
import { Thumbnail } from "@/components/atoms/Thumbnail";
import { ChoiceGroup } from "@/components/molecules/ChoiceGroup";
import { useToast } from "@/components/organisms/Toaster";
import { RawEditor } from "@/features/files/components/RawEditor";
import { useToolFile } from "@/features/files/useToolFile";
import { plural } from "@/lib/format";
import type { StepStatus } from "@/types/steps";
import { EPISODE_TYPES, isEpisodeType, parseEpisodes, setEpisodeType, type EpisodeRow, type EpisodeType } from "../parse";
import { previewSrc } from "../preview";
import { EpisodeEditor } from "./EpisodeEditor";
import type { ViewProps } from "./types";
import styles from "./EpisodeList.module.css";

const options = [
  { value: "main", label: "Main" },
  { value: "recap", label: "Recap", tone: "info" },
  { value: "filler", label: "Filler", tone: "warning" },
] as const;

function names(rows: EpisodeRow[]) {
  const shown = rows.slice(0, 4).map((r) => `episode ${r.number} (${r.type})`);
  return rows.length > 4 ? `${shown.join(", ")} and ${rows.length - 4} more` : shown.join(" and ");
}

function imageStatusLabel(row: EpisodeRow, verifiedStatus?: string) {
  const status = (verifiedStatus || row.imageStatus || "").toLowerCase();
  if (status === "invalid" || status.startsWith("invalid:")) return "Invalid image";
  if (status === "failed" || status.startsWith("failed:")) return "Download failed";
  if (status === "missing" || status.startsWith("missing ")) return "Missing image";
  if (status === "downloaded") return "Downloaded";
  if (status === "local upload") return "Local upload";
  if (!row.imageSourceUrl && !row.preview?.startsWith("images/")) return "Missing image";
  return "Remote preview";
}

function previewFor(toolId: string, filePath: string, preview: string | null | undefined, version?: number | null) {
  const value = preview?.trim();
  return previewSrc(toolId, filePath, value, version);
}

export function EpisodeList({ toolId, file, refreshKey, held, onStatus }: ViewProps) {
  const { data, loading, save, revalidate } = useToolFile(toolId, file.path);
  const content = data?.content ?? "";
  const rows = useMemo(() => parseEpisodes(content), [content]);

  // A script that just finished is what writes this file.
  useEffect(() => {
    if (refreshKey) void revalidate();
  }, [refreshKey, revalidate]);
  const [raw, setRaw] = useState(false);
  const [rawDirty, setRawDirty] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [mergeSources, setMergeSources] = useState<Array<{ id: string; label: string; count: number }>>([]);
  const [mergeSource, setMergeSource] = useState("");
  const [preferSourceTitles, setPreferSourceTitles] = useState(false);
  const [merging, setMerging] = useState(false);
  const [epQuery, setEpQuery] = useState("");
  const [epFilter, setEpFilter] = useState<"all" | "no-preview" | "estimated" | "special">("all");
  const toast = useToast();
  const showImageStatus = toolId === "public/tvmaze-importer";

  useEffect(() => {
    let active = true;
    void fetch(`/api/episodes/merge?tool=${encodeURIComponent(toolId)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((body: { sources?: Array<{ id: string; label: string; count: number }> } | null) => {
        if (!active) return;
        const list = body?.sources ?? [];
        setMergeSources(list);
        setMergeSource((prev) => (list.some((s) => s.id === prev) ? prev : list[0]?.id ?? ""));
      })
      .catch(() => {});
    return () => { active = false; };
  }, [toolId, refreshKey, data?.modifiedAt]);

  // Thumbnails only when the formatter actually downloaded previews. A
  // missing image stays out of the list instead of creating empty boxes.
  const thumbs = useMemo(
    () => rows.map((r) => previewFor(toolId, file.path, r.preview, data?.modifiedAt)),
    [rows, toolId, file.path, data?.modifiedAt],
  );
  const withImages = thumbs.some(Boolean);
  const previewCount = thumbs.filter(Boolean).length;

  const counts = EPISODE_TYPES.map((type) => ({ type, n: rows.filter((r) => r.type === type).length }));
  const bad = rows.find((r) => !isEpisodeType(r.type));
  const edited = rows.filter((r) => r.type !== "main");
  const localPreviewCount = rows.filter((row) => row.preview?.startsWith("images/") && row.imageStatus === "downloaded").length;
  const missingPreviewCount = rows.filter((_, idx) => !thumbs[idx]).length;
  const estimatedCount = rows.filter((row) => row.runtimeSource?.toLowerCase().includes("estimate")).length;
  const specialCount = rows.filter((row) => row.type !== "main").length;
  const visibleRows = useMemo(() => {
    const q = epQuery.trim().toLowerCase();
    return rows.filter((row) => {
      if (q && !row.number.toLowerCase().includes(q) && !row.title.toLowerCase().includes(q)) return false;
      if (epFilter === "no-preview") return !thumbs[row.index];
      if (epFilter === "estimated") return Boolean(row.runtimeSource?.toLowerCase().includes("estimate"));
      if (epFilter === "special") return row.type !== "main";
      return true;
    });
  }, [rows, epQuery, epFilter, thumbs]);

  useEffect(() => {
    let status: StepStatus;
    if (loading) status = { state: "pending", text: "Loading", ready: false };
    // Blocked rather than pending, so only the step that can act right now
    // (format) is highlighted.
    else if (!data?.exists) status = { state: "blocked", text: "Not generated yet", ready: false };
    else if (rows.length === 0) status = { state: "error", text: "No episodes found in the file", ready: false };
    else if (bad) status = { state: "error", text: `Episode ${bad.number} has the type "${bad.type}"`, ready: false };
    else {
      const summary = counts.filter((c) => c.n > 0).map((c) => `${c.n} ${c.type}`);
      status = {
        state: "done",
        text: `${plural(rows.length, "episode")}: ${summary.join(", ")}`,
        ready: true,
        // Any hand edit is lost on a rerun, and we can't tell which episodes
        // had one, so always ask. Types are the common case, so name those.
        replaceWarning: edited.length
          ? `This rewrites output.txt, so ${names(edited)} ${edited.length === 1 ? "goes" : "go"} back to main and any edits to the episodes are lost.`
          : "This rewrites output.txt, so any edits made to the episodes are lost.",
      };
    }
    onStatus({ ...status, modifiedAt: data?.modifiedAt ?? null });
    // counts and edited derive from rows, which already triggers this.
  }, [loading, data?.exists, data?.modifiedAt, rows, bad, onStatus]);

  async function saveEpisode(next: string, number: string) {
    const previous = await save(next);
    toast({
      tone: "success",
      message: `Saved episode ${number}`,
      action: { label: "Undo", run: () => void save(previous).catch(() => {}) },
    });
  }

  async function change(row: EpisodeRow, type: EpisodeType) {
    const before = row.type;
    try {
      const previous = await save(setEpisodeType(content, row.index, type));
      toast({
        tone: "success",
        message: `Episode ${row.number} is now ${type}`,
        action: { label: "Undo", run: () => void save(previous).catch(() => {}) },
      });
    } catch (e) {
      toast({ tone: "error", message: `Couldn't change episode ${row.number} from ${before}: ${(e as Error).message}` });
    }
  }

  async function uploadEpisodeImage(fileToUpload: File, index: number) {
    const extension = ({
      "image/png": ".png",
      "image/jpeg": ".jpg",
      "image/webp": ".webp",
      "image/gif": ".gif",
      "image/avif": ".avif",
    } as Record<string, string>)[fileToUpload.type];
    if (!extension) throw new Error("Choose a PNG, JPEG, WebP, GIF or AVIF image.");
    const rel = `data/images/episode-${index + 1}${extension}`;
    const send = async (replace: boolean) => {
      const form = new FormData();
      form.set("tool", toolId);
      form.set("path", rel);
      form.set("replace", String(replace));
      form.set("file", fileToUpload);
      const response = await fetch("/api/images", { method: "POST", body: form });
      const result = await response.json().catch(() => ({}));
      return { response, result };
    };
    let { response, result } = await send(false);
    if (response.status === 409 && window.confirm("Replace this episode's saved image?")) {
      ({ response, result } = await send(true));
    }
    if (!response.ok) throw new Error(result.error || "Couldn't save this image.");
    return rel.replace(/^data\//, "");
  }

  async function mergeFromSource() {
    if (!mergeSource || merging || rawDirty) return;
    setMerging(true);
    try {
      const response = await fetch("/api/episodes/merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ targetTool: toolId, sourceTool: mergeSource, preferSourceTitles }),
      });
      const result = (await response.json().catch(() => ({}))) as {
        error?: string;
        updated?: number;
        filledTitles?: number;
        filledDescriptions?: number;
        filledAired?: number;
        filledDuration?: number;
        copiedImages?: number;
      };
      if (!response.ok) throw new Error(result.error || "Merge failed");
      await revalidate();
      const parts = [
        result.filledTitles ? `${result.filledTitles} title(s)` : "",
        result.filledDescriptions ? `${result.filledDescriptions} description(s)` : "",
        result.filledAired ? `${result.filledAired} air date(s)` : "",
        result.filledDuration ? `${result.filledDuration} runtime(s)` : "",
        result.copiedImages ? `${result.copiedImages} image(s)` : "",
      ].filter(Boolean);
      toast({
        tone: "success",
        message: result.updated
          ? `Merged ${plural(result.updated, "episode")}${parts.length ? `: ${parts.join(", ")}` : ""}`
          : "No missing fields or previews needed from that source.",
      });
    } catch (e) {
      toast({ tone: "error", message: (e as Error).message || "Could not merge episodes" });
    } finally {
      setMerging(false);
    }
  }

  if (loading) {
    return (
      <div className={styles.skeleton} aria-label="Loading the episodes">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} height="2rem" />
        ))}
      </div>
    );
  }

  if (!data?.exists) {
    return <p className={styles.empty}>Run the format step above and the episodes show up here.</p>;
  }

  if (held) {
    return <p className={styles.empty}>{held}</p>;
  }

  return (
    <div className={styles.body}>
      {rows.length > 0 && (
        <section className={styles.reviewSummary} aria-label="Import preview summary">
          <div className={styles.summaryMetric}>
            <strong>{rows.length}</strong>
            <span>{plural(rows.length, "episode")} ready to review</span>
          </div>
          <div className={styles.summaryMetric}>
            <strong>{showImageStatus ? `${localPreviewCount} / ${rows.length}` : `${previewCount} / ${rows.length}`}</strong>
            <span>{showImageStatus ? "episode images saved locally" : "preview images available"}</span>
          </div>
          <p>{showImageStatus
            ? "Review episode metadata and the TVmaze image download status. TVmaze data is provided under CC BY-SA; source links are kept with each episode."
            : "Review titles, dates and episode types here before uploading. Available preview images are downloaded during formatting."}</p>
        </section>
      )}
      {rows.length > 0 && (
        <div className={styles.filterBar}>
          <div className={styles.filterSearch}>
            <Search size={13} aria-hidden className={styles.filterSearchIcon} />
            <input
              type="search"
              aria-label="Filter episodes by number or title"
              placeholder="Filter episodes…"
              value={epQuery}
              onChange={(e) => setEpQuery(e.target.value)}
              className={styles.filterSearchInput}
            />
          </div>
          <div className={styles.filterPills} role="group" aria-label="Episode quick filters">
            {(
              [
                { id: "all", label: `All (${rows.length})` },
                { id: "no-preview", label: `Missing preview (${missingPreviewCount})` },
                ...(estimatedCount > 0 ? [{ id: "estimated" as const, label: `Estimated runtime (${estimatedCount})` }] : []),
                ...(specialCount > 0 ? [{ id: "special" as const, label: `Filler / Recap (${specialCount})` }] : []),
              ] as const
            ).map((pill) => (
              <button
                key={pill.id}
                type="button"
                className={`${styles.filterPill} ${epFilter === pill.id ? styles.filterPillActive : ""}`}
                onClick={() => setEpFilter(pill.id)}
              >
                {pill.label}
              </button>
            ))}
          </div>
        </div>
      )}
      {rows.length > 0 && (
        <div className={styles.list}>
          <div className={styles.head} aria-hidden>
            <span>Episode</span>
            <span>Title</span>
            <span className={styles.aired}>Aired</span>
            <span>Type</span>
          </div>
          <ul className={styles.rows} aria-label="Episodes">
            {visibleRows.length === 0 ? (
              <li className={styles.empty}>No episodes match the current filter.</li>
            ) : (
              visibleRows.map((row) => (
              <li key={row.index} className={styles.row}>
                <button
                  type="button"
                  className={styles.open}
                  disabled={rawDirty}
                  aria-label={`Edit episode ${row.number}, ${row.title || "no title"}`}
                  onClick={() => setOpen(row.index)}
                >
                  <span className={styles.number}>{row.number}</span>
                  <span className={styles.title} title={row.title}>
                    {withImages && (
                      <span className={styles.thumbSlot}>
                        {thumbs[row.index] ? (
                          <Thumbnail src={thumbs[row.index]!} alt="" className={styles.thumb} />
                        ) : (
                          <span className={styles.noThumb} title="No preview, this episode uploads without one">
                            <ImageOff size={14} aria-hidden />
                          </span>
                        )}
                      </span>
                    )}
                    <span className={styles.titleText}>{row.title || "No title"}</span>
                    {showImageStatus && <span className={styles.imageStatus}>{imageStatusLabel(row)}</span>}
                    {row.runtimeSource?.toLowerCase().includes("estimate") && <span className={styles.estimateBadge}>Estimated runtime</span>}
                    <Pencil size={13} aria-hidden className={styles.pencil} />
                  </span>
                  <span className={styles.aired}>{row.aired ?? "No date"}</span>
                </button>
                <ChoiceGroup
                  label={`Type of episode ${row.number}`}
                  options={options}
                  value={row.type}
                  invalid={!isEpisodeType(row.type)}
                  disabled={rawDirty}
                  onChange={(type) => void change(row, type)}
                />
              </li>
              ))
            )}
          </ul>
        </div>
      )}

      {rawDirty ? (
        <p className={styles.note}>Save or reload the raw text below before editing episodes here.</p>
      ) : (
        rows.length > 0 && <p className={styles.tip}>Click an episode to edit its titles, dates, description and links.</p>
      )}

      <EpisodeEditor content={content} rows={rows} index={open} onIndexChange={setOpen}
        onSave={saveEpisode}
        onUploadPreview={uploadEpisodeImage}
        imageSrc={(preview) => previewFor(toolId, file.path, preview, data?.modifiedAt)}
      />

      {rows.length > 0 && mergeSources.length > 0 && (
        <div className={styles.mergeBar}>
          <span className={styles.mergeLabel}>
            <GitMerge size={14} aria-hidden />
            Merge missing fields from
          </span>
          <select
            className={styles.mergeSelect}
            aria-label="Source importer to merge from"
            value={mergeSource}
            disabled={merging || rawDirty}
            onChange={(e) => setMergeSource(e.target.value)}
          >
            {mergeSources.map((src) => (
              <option key={src.id} value={src.id}>
                {src.label} ({src.count} ep)
              </option>
            ))}
          </select>
          <label className={styles.mergeCheck}>
            <input
              type="checkbox"
              checked={preferSourceTitles}
              disabled={merging || rawDirty}
              onChange={(e) => setPreferSourceTitles(e.target.checked)}
            />
            Prefer source titles
          </label>
          <Button variant="secondary" loading={merging} disabled={rawDirty || !mergeSource} onClick={() => void mergeFromSource()}>
            Merge
          </Button>
        </div>
      )}

      <div className={styles.actions}>
        <Button variant="ghost" onClick={() => setRaw((v) => !v)} aria-expanded={raw}>
          <FileText size={14} aria-hidden />
          {raw ? "Hide the raw text" : "Edit the raw text"}
        </Button>
      </div>

      {raw && <RawEditor toolId={toolId} file={file} refreshKey={refreshKey} onDirtyChange={setRawDirty} />}
    </div>
  );
}
