// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { ExternalLink, ImageOff } from "lucide-react";
import { RawEditor } from "@/features/files/components/RawEditor";
import { useToolFile } from "@/features/files/useToolFile";
import { useToast } from "@/components/organisms/Toaster";
import { previewSrc } from "../preview";
import type { ViewProps } from "./types";
import styles from "./CharacterPreview.module.css";

const MIME_EXTENSIONS: Record<string, string> = {
  "image/png": ".png",
  "image/jpeg": ".jpg",
  "image/webp": ".webp",
  "image/gif": ".gif",
  "image/avif": ".avif",
};

type Metadata = {
  series: string;
  comicTitle: string;
  mediaType: string;
  slug: string;
  mdId: string;
  source: string;
};

type Character = {
  name: string;
  other: string;
  role: string;
  description: string;
  portrait: string;
  source: string;
  tags: string[];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readMetadata(content: string): Metadata | null {
  try {
    const value: unknown = JSON.parse(content);
    if (!isRecord(value)) return null;
    if (
      typeof value.series !== "string" ||
      typeof value.comic_title !== "string" ||
      typeof value.media_type !== "string" ||
      typeof value.slug !== "string" ||
      typeof value.md_id !== "string" ||
      typeof value.source !== "string"
    ) return null;
    return {
      series: value.series,
      comicTitle: value.comic_title,
      mediaType: value.media_type,
      slug: value.slug,
      mdId: value.md_id,
      source: value.source,
    };
  } catch {
    return null;
  }
}

function replacePortraitLine(content: string, index: number, portrait: string) {
  let current = -1;
  let found = false;
  const updated = content.split(/(?=^Character\s+\d+:\s*)/m).map((block) => {
    if (!/^Character\s+\d+:\s*/.test(block)) return block;
    current += 1;
    if (current !== index) return block;
    found = /^Portrait:.*$/m.test(block);
    return found ? block.replace(/^Portrait:.*$/m, `Portrait: ${portrait}`) : block;
  });
  return found ? updated.join("") : null;
}

function updateMetadataPortrait(content: string, index: number, portrait: string) {
  try {
    const parsed: unknown = JSON.parse(content);
    if (!isRecord(parsed) || !Array.isArray(parsed.characters)) return null;
    const characters: unknown[] = parsed.characters;
    const character = characters[index];
    if (!isRecord(character)) return null;
    const updatedCharacters = [...characters];
    updatedCharacters[index] = { ...character, local_image: portrait };
    return `${JSON.stringify({ ...parsed, characters: updatedCharacters }, null, 2)}\n`;
  } catch {
    return null;
  }
}

function updateCharacterBlock(content: string, index: number, character: Character) {
  let current = -1;
  let found = false;
  const updated = content.split(/(?=^Character\s+\d+:\s*)/m).map((block) => {
    if (!/^Character\s+\d+:\s*/.test(block)) return block;
    current += 1;
    if (current !== index) return block;
    const lines = block.split(/\r?\n/);
    const header = lines[0].match(/^(Character\s+\d+:)/);
    if (!header) return block;
    found = true;
    lines[0] = `${header[1]} (${character.role || "supporting"})`;
    for (const [key, value] of [
      ["Name", character.name],
      ["Other", character.other],
      ["Description", character.description],
      ["Tags", character.tags.join(", ")],
      ["Portrait", character.portrait],
      ["Source", character.source],
    ]) {
      const fieldIndex = lines.findIndex((line) => new RegExp(`^${key}:`, "i").test(line));
      if (!value && key !== "Name") {
        if (fieldIndex >= 0) lines.splice(fieldIndex, 1);
      } else if (fieldIndex >= 0) {
        lines[fieldIndex] = `${key}: ${value}`;
      } else {
        lines.push(`${key}: ${value}`);
      }
    }
    return lines.join("\n");
  });
  return found ? updated.join("") : null;
}

function updateMetadataCharacter(content: string, index: number, draft: Character) {
  try {
    const parsed: unknown = JSON.parse(content);
    if (!isRecord(parsed) || !Array.isArray(parsed.characters)) return null;
    const characters: unknown[] = parsed.characters;
    const current = characters[index];
    if (!isRecord(current)) return null;
    const updatedCharacters = [...characters];
    const updated: Record<string, unknown> = {
      ...current,
      name: draft.name,
      native: draft.other,
      role: draft.role,
      description: draft.description,
      source: draft.source,
      tags: draft.tags,
    };
    if (/^images\/char-\d+\.(?:png|jpe?g|webp|gif|avif)$/i.test(draft.portrait)) {
      updated.local_image = draft.portrait;
    } else {
      updated.image_url = draft.portrait;
      updated.local_image = "";
    }
    updatedCharacters[index] = updated;
    return `${JSON.stringify({ ...parsed, characters: updatedCharacters }, null, 2)}\n`;
  } catch {
    return null;
  }
}

function removeCharacterBlock(content: string, index: number) {
  let current = -1;
  let removed = false;
  const remaining = content.split(/(?=^Character\s+\d+:\s*)/m).filter((block) => {
    if (!/^Character\s+\d+:\s*/.test(block)) return true;
    current += 1;
    if (current !== index) return true;
    removed = true;
    return false;
  });
  return removed ? remaining.join("") : null;
}

function removeMetadataCharacter(content: string, index: number) {
  try {
    const parsed: unknown = JSON.parse(content);
    if (!isRecord(parsed) || !Array.isArray(parsed.characters) || index >= parsed.characters.length) return null;
    const characters = [...parsed.characters];
    characters.splice(index, 1);
    return `${JSON.stringify({ ...parsed, characters }, null, 2)}\n`;
  } catch {
    return null;
  }
}

function parseCharacters(content: string): Character[] {
  return content.split(/\r?\n(?=Character\s+\d+:\s*)/).flatMap((block) => {
    const lines = block.split(/\r?\n/);
    const header = lines[0]?.match(/^Character\s+\d+:\s*(?:\(([^)]+)\))?/);
    if (!header) return [];
    const character: Character = { name: "", other: "", role: header[1] || "supporting", description: "", portrait: "", source: "", tags: [] };
    for (const line of lines.slice(1)) {
      const separator = line.indexOf(":");
      if (separator < 0) continue;
      const key = line.slice(0, separator).trim().toLowerCase();
      const value = line.slice(separator + 1).trim();
      if (key === "name") character.name = value;
      else if (key === "other") character.other = value;
      else if (key === "description") character.description = value;
      else if (key === "portrait") character.portrait = value;
      else if (key === "source") character.source = value;
      else if (key === "tags") character.tags = value.split(",").map((tag) => tag.trim()).filter(Boolean);
    }
    return character.name ? [character] : [];
  });
}

function safeHttpUrl(value: string) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch {
    return "";
  }
}

function urlBasename(value: string) {
  try {
    const pathname = new URL(value).pathname;
    const part = pathname.split("/").pop() || "";
    return decodeURIComponent(part).toLowerCase();
  } catch {
    const cleaned = value.split(/[?#]/)[0];
    return (cleaned.split("/").pop() || "").toLowerCase();
  }
}

function normalizeMatchKey(value: string) {
  return value.toLowerCase().replace(/\.[a-z0-9]+$/i, "").replace(/[^a-z0-9]+/g, "");
}

function Portrait({ src, name }: { src: string; name: string }) {
  const [failed, setFailed] = useState(false);
  if (!src || failed) {
    return (
      <div className={styles.portraitMissing}>
        <ImageOff size={20} aria-hidden />
        <span>Portrait unavailable</span>
      </div>
    );
  }
  return <img className={styles.portrait} src={src} alt={`${name} portrait`} loading="lazy" referrerPolicy="no-referrer" onError={() => setFailed(true)} />;
}

export function CharacterPreview({ toolId, file, refreshKey, held, onStatus }: ViewProps) {
  const { data, loading, error, revalidate, save } = useToolFile(toolId, file.path);
  const { data: metadataFile, loading: metadataLoading, error: metadataError, revalidate: revalidateMetadata, save: saveMetadata } = useToolFile(
    toolId,
    "data/characters.json",
  );
  const [dirty, setDirty] = useState(false);
  const [uploadingIndex, setUploadingIndex] = useState<number | null>(null);
  const [bulkUploading, setBulkUploading] = useState(false);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [draft, setDraft] = useState<Character | null>(null);
  const [removeIndex, setRemoveIndex] = useState<number | null>(null);
  const [savingReview, setSavingReview] = useState(false);
  const [rawEditorOpen, setRawEditorOpen] = useState(false);
  const onDirtyChange = useCallback((value: boolean) => setDirty(value), []);
  const metadata = useMemo(() => readMetadata(metadataFile?.content ?? ""), [metadataFile?.content]);
  const characters = useMemo(() => parseCharacters(data?.content ?? ""), [data?.content]);
  const toast = useToast();

  useEffect(() => {
    if (refreshKey) {
      void revalidate();
      void revalidateMetadata();
    }
  }, [refreshKey, revalidate, revalidateMetadata]);

  useEffect(() => {
    let status;
    if (loading || metadataLoading) status = { state: "pending" as const, text: "Loading", ready: false };
    else if (error || metadataError) status = { state: "error" as const, text: "Could not load character files", ready: false };
    else if (held) status = { state: "blocked" as const, text: "Waiting for previous step", ready: false };
    else if (!data?.exists || !metadataFile?.exists) {
      status = { state: "blocked" as const, text: "Import characters to see the preview", ready: false };
    } else if (!metadata) status = { state: "error" as const, text: "Character metadata is invalid", ready: false };
    else if (!characters.length) status = { state: "error" as const, text: "No characters to preview", ready: false };
    else if (dirty || editingIndex !== null || removeIndex !== null || savingReview) {
      status = { state: "pending" as const, text: "Finish the character review before continuing", ready: false };
    }
    else {
      status = {
        state: "done" as const,
        text: `${characters.length} characters ready to upload`,
        ready: true,
        replaceWarning: "A new import replaces the current character list and its review edits.",
      };
    }
    onStatus({ ...status, modifiedAt: data?.modifiedAt ?? null });
  }, [
    characters.length,
    data?.exists,
    data?.modifiedAt,
    dirty,
    editingIndex,
    error,
    held,
    loading,
    metadata,
    metadataError,
    metadataFile?.exists,
    metadataLoading,
    onStatus,
    rawEditorOpen,
    removeIndex,
    savingReview,
  ]);

  async function saveReviewFiles(nextText: string, nextMetadata: string) {
    const previousText = data?.content ?? "";
    setSavingReview(true);
    try {
      await save(nextText);
      try {
        await saveMetadata(nextMetadata);
      } catch (metadataError) {
        try {
          await save(previousText);
        } catch (rollbackError) {
          throw new Error(
            `Saving character metadata failed: ${(metadataError as Error).message}. Restoring the text file also failed: ${(rollbackError as Error).message}. Review both files before uploading.`,
          );
        }
        throw metadataError;
      }
      await Promise.all([revalidate(), revalidateMetadata()]);
    } finally {
      setSavingReview(false);
    }
  }

  function startEditing(index: number) {
    if (dirty || rawEditorOpen || savingReview || uploadingIndex !== null || bulkUploading) return;
    const character = characters[index];
    if (!character) return;
    setDraft({ ...character, tags: [...character.tags] });
    setEditingIndex(index);
    setRemoveIndex(null);
  }

  async function saveCharacter(index: number) {
    if (!draft || editingIndex !== index || savingReview) return;
    const character: Character = {
      ...draft,
      name: draft.name.replace(/[\r\n]+/g, " ").trim(),
      other: draft.other.replace(/[\r\n]+/g, " ").trim(),
      role: draft.role.replace(/[\r\n()]+/g, " ").trim() || "supporting",
      description: draft.description.replace(/[\r\n]+/g, " ").trim(),
      portrait: draft.portrait.replace(/[\r\n]+/g, " ").trim(),
      source: draft.source.replace(/[\r\n]+/g, " ").trim(),
      tags: draft.tags.map((tag) => tag.replace(/[\r\n]+/g, " ").trim()).filter(Boolean),
    };
    if (!character.name) {
      toast({ tone: "error", message: "Character name cannot be empty." });
      return;
    }
    const nextText = updateCharacterBlock(text, index, character);
    const nextMetadata = updateMetadataCharacter(metadataFile?.content ?? "", index, character);
    if (nextText === null || nextMetadata === null) {
      toast({ tone: "error", message: "Could not match this character to the saved review data." });
      return;
    }
    try {
      await saveReviewFiles(nextText, nextMetadata);
      setEditingIndex(null);
      setDraft(null);
      toast({ tone: "success", message: `Saved changes to ${character.name}.` });
    } catch (saveError) {
      toast({ tone: "error", message: `Couldn't save character: ${(saveError as Error).message}` });
    }
  }

  async function removeCharacter(index: number) {
    if (dirty || rawEditorOpen || editingIndex !== null || savingReview) return;
    const nextText = removeCharacterBlock(text, index);
    const nextMetadata = removeMetadataCharacter(metadataFile?.content ?? "", index);
    if (nextText === null || nextMetadata === null) {
      toast({ tone: "error", message: "Could not match this character to the saved review data." });
      return;
    }
    try {
      await saveReviewFiles(nextText, nextMetadata);
      setRemoveIndex(null);
      toast({ tone: "success", message: `Removed ${characters[index]?.name ?? "character"}.` });
    } catch (saveError) {
      toast({ tone: "error", message: `Couldn't remove character: ${(saveError as Error).message}` });
    }
  }

  async function savePortraitFile(image: File, index: number) {
    const extension = MIME_EXTENSIONS[image.type.toLowerCase()];
    if (!extension) {
      throw new Error("Choose a PNG, JPEG, WebP, GIF or AVIF portrait.");
    }
    const portrait = `images/char-${index + 1}${extension}`;
    const form = new FormData();
    form.set("tool", toolId);
    form.set("path", `data/${portrait}`);
    form.set("replace", "true");
    form.set("file", image);
    const response = await fetch("/api/images", { method: "POST", body: form });
    const result: unknown = await response.json().catch(() => ({}));
    if (!response.ok) {
      const message = isRecord(result) && typeof result.error === "string" ? result.error : "Could not save portrait.";
      throw new Error(message);
    }
    return portrait;
  }

  async function uploadPortrait(image: File, index: number) {
    if (dirty || rawEditorOpen || editingIndex !== null || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading) return;
    setUploadingIndex(index);
    try {
      const portrait = await savePortraitFile(image, index);
      const nextText = replacePortraitLine(data?.content ?? "", index, portrait);
      const nextMetadata = updateMetadataPortrait(metadataFile?.content ?? "", index, portrait);
      if (nextText === null || nextMetadata === null) {
        throw new Error("Could not match this portrait to the saved character data.");
      }
      await saveReviewFiles(nextText, nextMetadata);
      toast({ tone: "success", message: `Saved a local portrait for ${characters[index]?.name ?? "character"}.` });
      await Promise.all([revalidate(), revalidateMetadata()]);
    } catch (uploadError) {
      toast({ tone: "error", message: `Couldn't save portrait: ${(uploadError as Error).message}` });
    } finally {
      setUploadingIndex(null);
    }
  }

  async function uploadMatchedPortraits(files: FileList) {
    if (dirty || rawEditorOpen || editingIndex !== null || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading) return;
    const validFiles = Array.from(files).filter((item) => Boolean(MIME_EXTENSIONS[item.type.toLowerCase()]));
    if (!validFiles.length) {
      toast({ tone: "error", message: "No supported PNG, JPEG, WebP, GIF or AVIF images were selected." });
      return;
    }

    const byBasename = new Map<string, File>();
    const byStem = new Map<string, File>();
    for (const item of validFiles) {
      const base = item.name.toLowerCase();
      byBasename.set(base, item);
      byStem.set(normalizeMatchKey(item.name), item);
    }

    const matches: Array<{ index: number; file: File }> = [];
    for (let index = 0; index < characters.length; index += 1) {
      const character = characters[index];
      const base = urlBasename(character.portrait);
      const matched =
        (base ? byBasename.get(base) : undefined) ??
        byStem.get(normalizeMatchKey(character.name));
      if (matched) matches.push({ index, file: matched });
    }

    if (!matches.length) {
      toast({ tone: "error", message: "None of the selected images matched the character portrait filenames or names." });
      return;
    }

    setBulkUploading(true);
    try {
      let nextText = data?.content ?? "";
      let nextMetadata = metadataFile?.content ?? "";
      let savedCount = 0;
      for (const { index, file: matchedFile } of matches) {
        const portrait = await savePortraitFile(matchedFile, index);
        const updatedText = replacePortraitLine(nextText, index, portrait);
        const updatedMeta = updateMetadataPortrait(nextMetadata, index, portrait);
        if (updatedText !== null && updatedMeta !== null) {
          nextText = updatedText;
          nextMetadata = updatedMeta;
          savedCount += 1;
        }
      }
      await saveReviewFiles(nextText, nextMetadata);
      toast({ tone: "success", message: `Matched and saved ${savedCount} local portrait${savedCount === 1 ? "" : "s"}.` });
      await Promise.all([revalidate(), revalidateMetadata()]);
    } catch (uploadError) {
      toast({ tone: "error", message: `Couldn't save matched portraits: ${(uploadError as Error).message}` });
    } finally {
      setBulkUploading(false);
    }
  }

  if (held) return <p>{held}</p>;

  const text = data?.content ?? "";
  return (
    <div className={styles.body}>
      {metadata && (
        <section className={styles.titleSummary} aria-label="Imported title details">
          <div><span>ComicK title</span><strong>{metadata.comicTitle}</strong></div>
          <div><span>Source title</span><strong>{metadata.series}</strong></div>
          <div><span>ComicK type / slug</span><strong>{metadata.mediaType} · {metadata.slug}</strong></div>
          <div><span>ComicK md_id</span><strong>{metadata.mdId}</strong></div>
          <div><span>Character source</span><strong>{metadata.source}</strong></div>
          <div><span>Characters</span><strong>{characters.length}</strong></div>
        </section>
      )}

      <p className={styles.help}>
        Review the exact character text that will be uploaded. Roles and tags/aliases are included in each request.
        Click a character name or its Edit character button to change it, or use Remove character on its card. If a source blocks a portrait, save the page in your browser (Ctrl+S → Webpage, Complete) and use Match local portraits to import the saved images at once, or choose a local image per character.
      </p>

      {characters.length > 0 && (
        <div>
          <label
            className={`${styles.uploadPortrait} ${
              dirty || rawEditorOpen || editingIndex !== null || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading
                ? styles.disabled
                : ""
            }`}
          >
            {bulkUploading ? "Matching local portraits…" : "Match local portraits"}
            <input
              type="file"
              multiple
              accept="image/png,image/jpeg,image/webp,image/gif,image/avif"
              aria-label="Match local portraits from saved files"
              disabled={dirty || rawEditorOpen || editingIndex !== null || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading}
              onChange={(event) => {
                const files = event.currentTarget.files;
                if (files && files.length > 0) void uploadMatchedPortraits(files);
                event.currentTarget.value = "";
              }}
            />
          </label>
        </div>
      )}

      {error || metadataError ? (
        <p className={styles.problem}>Could not load the saved character preview.</p>
      ) : characters.length === 0 ? (
        <p className={styles.empty}>{data?.exists ? "No characters remain. Run the import again to restore them." : "Run the import to preview the characters."}</p>
      ) : (
        <ul className={styles.grid}>
          {characters.map((character, index) => {
            const localPortrait = previewSrc(toolId, file.path, character.portrait, data?.modifiedAt);
            const portrait = localPortrait || safeHttpUrl(character.portrait);
            const source = safeHttpUrl(character.source);
            return (
              <li className={styles.card} key={`${character.name}-${index}`}>
                <div className={styles.cardMain}>
                  <Portrait key={portrait || character.name} src={portrait} name={character.name} />
                  <div className={styles.info}>
                    <h3>
                      <span>#{index + 1} </span>
                      <button
                        type="button"
                        className={styles.editName}
                        aria-label={`Edit ${character.name}`}
                        disabled={dirty || rawEditorOpen || savingReview || uploadingIndex !== null || bulkUploading}
                        onClick={() => startEditing(index)}
                      >
                        {character.name}
                      </button>
                    </h3>
                    <span className={styles.role}>#{index + 1} · {character.role}</span>
                    {character.other && <p>Other name: {character.other}</p>}
                    {character.description && <p>{character.description}</p>}
                    {source && (
                      <a href={source} target="_blank" rel="noreferrer">
                        {metadata?.source.toLowerCase().includes("anilist") ? "AniList profile" : "Anime-Planet profile"} <ExternalLink size={13} aria-hidden />
                      </a>
                    )}
                    <label
                      className={`${styles.uploadPortrait} ${
                        dirty || rawEditorOpen || editingIndex === index || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading
                          ? styles.disabled
                          : ""
                      }`}
                    >
                      {uploadingIndex === index ? "Saving portrait…" : editingIndex === index ? "Finish editing before changing portrait" : "Choose local portrait"}
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp,image/gif,image/avif"
                        aria-label={`Choose local portrait for ${character.name}`}
                        disabled={dirty || rawEditorOpen || editingIndex === index || removeIndex !== null || savingReview || uploadingIndex !== null || bulkUploading}
                        onChange={(event) => {
                          const image = event.currentTarget.files?.[0];
                          event.currentTarget.value = "";
                          if (image) void uploadPortrait(image, index);
                        }}
                      />
                    </label>
                  </div>
                </div>
                {character.tags.length > 0 && (
                  <div className={styles.tags} aria-label={`Tags for ${character.name}`}>
                    {character.tags.map((tag) => <span key={tag}>{tag}</span>)}
                  </div>
                )}
                {editingIndex === index && draft && (
                  <form
                    className={styles.inlineEditor}
                    onSubmit={(event) => {
                      event.preventDefault();
                      void saveCharacter(index);
                    }}
                  >
                    <label className={styles.editField}>
                      Name
                      <input value={draft.name} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
                    </label>
                    <label className={styles.editField}>
                      Role
                      <input value={draft.role} onChange={(event) => setDraft({ ...draft, role: event.target.value })} />
                    </label>
                    <label className={styles.editField}>
                      Other name
                      <input value={draft.other} onChange={(event) => setDraft({ ...draft, other: event.target.value })} />
                    </label>
                    <label className={styles.editField}>
                      Description
                      <input value={draft.description} onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
                    </label>
                    <label className={styles.editField}>
                      Tags / Aliases (one per line)
                      <textarea
                        rows={4}
                        value={draft.tags.join("\n")}
                        onChange={(event) =>
                          setDraft({
                            ...draft,
                            tags: event.target.value.split(/[\r\n,]+/).map((tag) => tag.trim()).filter(Boolean),
                          })
                        }
                      />
                    </label>
                    <label className={styles.editField}>
                      Portrait URL or local path
                      <input value={draft.portrait} onChange={(event) => setDraft({ ...draft, portrait: event.target.value })} />
                    </label>
                    <label className={styles.editField}>
                      Source URL
                      <input value={draft.source} onChange={(event) => setDraft({ ...draft, source: event.target.value })} />
                    </label>
                    <div className={styles.cardActions}>
                      <button type="submit" className={styles.actionButton} disabled={savingReview || uploadingIndex !== null}>
                        {savingReview ? "Saving…" : "Save changes"}
                      </button>
                      <button
                        type="button"
                        className={styles.actionButton}
                        disabled={savingReview || uploadingIndex !== null}
                        onClick={() => {
                          setEditingIndex(null);
                          setDraft(null);
                        }}
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                )}
                {editingIndex !== index && (
                  <div className={styles.cardActions}>
                    <button
                      type="button"
                      className={styles.actionButton}
                      disabled={dirty || rawEditorOpen || savingReview || uploadingIndex !== null || bulkUploading}
                      onClick={() => startEditing(index)}
                    >
                      Edit character
                    </button>
                    {removeIndex === index ? (
                      <>
                        <span className={styles.removePrompt}>Remove {character.name}?</span>
                        <button
                          type="button"
                          className={`${styles.actionButton} ${styles.removeButton}`}
                          disabled={savingReview || uploadingIndex !== null || bulkUploading}
                          onClick={() => void removeCharacter(index)}
                        >
                          {savingReview ? "Removing…" : "Confirm remove"}
                        </button>
                        <button
                          type="button"
                          className={styles.actionButton}
                          disabled={savingReview || uploadingIndex !== null || bulkUploading}
                          onClick={() => setRemoveIndex(null)}
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        className={`${styles.actionButton} ${styles.removeButton}`}
                        disabled={dirty || rawEditorOpen || savingReview || uploadingIndex !== null || bulkUploading}
                        onClick={() => setRemoveIndex(index)}
                      >
                        Remove character
                      </button>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <details className={styles.editor} onToggle={(event) => setRawEditorOpen(event.currentTarget.open)}>
        <summary>Edit the text that will be uploaded</summary>
        <RawEditor toolId={toolId} file={file} refreshKey={refreshKey} onDirtyChange={onDirtyChange} />
      </details>
    </div>
  );
}
