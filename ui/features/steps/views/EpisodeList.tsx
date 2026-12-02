// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useEffect, useMemo, useState } from "react";
import { FileText, ImageOff, Pencil } from "lucide-react";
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

function previewFor(toolId: string, filePath: string, preview: string | null | undefined, version?: number | null) {
  const value = preview?.trim();
  // IMDb URLs are taken from the user-supplied response and restricted to
  // its image CDN. Other tools continue to show only local preview files.
  if (toolId === "public/imdb-importer" && value && /^https:\/\/(?:m\.media-amazon\.com|images-na\.ssl-images-amazon\.com)\//i.test(value)) return value;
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
  const toast = useToast();
  const [imdbImagesEnabled, setImdbImagesEnabled] = useState(false);
  const [imageBusy, setImageBusy] = useState<string | null>(null);
  const [bulkProgress, setBulkProgress] = useState<{ done: number; total: number } | null>(null);

  useEffect(() => {
    if (toolId !== "public/imdb-importer") return;
    void fetch("/api/images?mode=imdb-image-status").then((r) => r.ok ? r.json() : null)
      .then((result) => setImdbImagesEnabled(result?.enabled === true)).catch(() => setImdbImagesEnabled(false));
  }, [toolId]);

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
  const estimatedRuntimeCount = rows.filter((row) => row.runtimeSource?.toLowerCase().includes("estimate")).length;
  const requireLocalPreviews = toolId === "public/imdb-importer";
  const localPreviewCount = rows.filter((row) => /^images\/(?:episode-[1-9]\d*|episodes\/tt\d+)\.(?:png|jpe?g|webp|gif|avif)$/i.test(row.preview ?? "")).length;
  const missingLocalPreviews = rows.length - localPreviewCount;

  useEffect(() => {
    let status: StepStatus;
    if (loading) status = { state: "pending", text: "Loading", ready: false };
    // Blocked rather than pending, so only the step that can act right now
    // (format) is highlighted.
    else if (!data?.exists) status = { state: "blocked", text: "Not generated yet", ready: false };
    else if (rows.length === 0) status = { state: "error", text: "No episodes found in the file", ready: false };
    else if (bad) status = { state: "error", text: `Episode ${bad.number} has the type "${bad.type}"`, ready: false };
    else if (requireLocalPreviews && missingLocalPreviews) status = { state: "error", text: `Add local images in Review (${missingLocalPreviews} episode image${missingLocalPreviews === 1 ? "" : "s"} still required)`, ready: false };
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
  }, [loading, data?.exists, data?.modifiedAt, rows, bad, onStatus, requireLocalPreviews, missingLocalPreviews]);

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
    const extension = ({ "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif", "image/avif": ".avif" } as Record<string, string>)[fileToUpload.type];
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
    if (response.status === 409 && window.confirm("Replace this episode's saved image?")) ({ response, result } = await send(true));
    if (!response.ok) throw new Error(result.error || "Couldn't save this image.");
    return rel.replace(/^data\//, "");
  }

  async function downloadEpisodeImage(row: EpisodeRow) {
    if (!row.imdbId) throw new Error("This episode is missing a valid IMDb ID. Re-import the episode data first.");
    setImageBusy(row.imdbId);
    try {
      const response = await fetch("/api/images", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action: "download-imdb", episodeId: row.imdbId }),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(result.error || "Image download failed.");
      await revalidate();
      return String(result.path);
    } finally {
      setImageBusy(null);
    }
  }

  async function downloadAllImages() {
    const candidates = rows.filter((row) => row.imdbId && row.imageSourceUrl && !/^images\//.test(row.preview ?? ""));
    if (!candidates.length) return;
    if (!window.confirm(`Download and validate IMDb preview images for ${candidates.length} episode(s)? This requires image-download permission under your applicable IMDb license.`)) return;
    setBulkProgress({ done: 0, total: candidates.length });
    let failed = 0;
    for (const [index, row] of candidates.entries()) {
      try { await downloadEpisodeImage(row); }
      catch (error) { failed++; toast({ tone: "error", message: `Episode ${row.number}: ${(error as Error).message}` }); }
      setBulkProgress({ done: index + 1, total: candidates.length });
    }
    setImageBusy(null);
    setBulkProgress(null);
    toast({ tone: failed ? "error" : "success", message: failed ? `Downloaded images with ${failed} failure(s). Retry failed episodes individually.` : `Downloaded ${candidates.length} episode images.` });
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
            <strong>{requireLocalPreviews ? `${localPreviewCount} / ${rows.length}` : `${previewCount} / ${rows.length}`}</strong>
            <span>{requireLocalPreviews ? "required local images added" : "preview images available"}</span>
          </div>
          <p>{toolId === "public/imdb-importer"
            ? `Review titles, dates and episode types here before uploading. Remote IMDb images are previews only until downloaded and validated locally.${estimatedRuntimeCount ? ` ${estimatedRuntimeCount} episode(s) use an estimated series runtime; verify each before upload.` : ""}`
            : "Review titles, dates and episode types here before uploading. Available preview images are downloaded during formatting."}</p>
        </section>
      )}
      {requireLocalPreviews && rows.length > 0 && (
        <div className={styles.actions}>
          <Button variant="secondary" disabled={!imdbImagesEnabled || !!imageBusy || !!bulkProgress || !rows.some((row) => row.imdbId && row.imageSourceUrl && !/^images\//.test(row.preview ?? ""))} onClick={() => void downloadAllImages()}>
            {bulkProgress ? `Downloading ${bulkProgress.done}/${bulkProgress.total}...` : "Download available IMDb images"}
          </Button>
          {!imdbImagesEnabled && <span className={styles.note}>IMDb image downloads are disabled. Enable only if your license permits local downloading and ComicK upload.</span>}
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
            {rows.map((row) => (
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
                    {requireLocalPreviews && <span className={styles.imageStatus}>{row.imageStatus?.toLowerCase().startsWith("failed") ? "Download failed" : row.preview?.startsWith("images/") ? "Local image" : row.imageSourceUrl ? "Remote preview" : "No image URL"}</span>}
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
            ))}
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
        imageSrc={(preview) => previewFor(toolId, file.path, preview, data?.modifiedAt)}
        requireLocalPreview={requireLocalPreviews}
        onUploadPreview={requireLocalPreviews ? uploadEpisodeImage : undefined}
        onDownloadPreview={requireLocalPreviews ? (at) => downloadEpisodeImage(rows.find((row) => row.index === at)!) : undefined}
        downloadEnabled={imdbImagesEnabled}
        downloadingEpisodeId={imageBusy}
      />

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
