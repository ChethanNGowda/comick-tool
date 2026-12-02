// SPDX-License-Identifier: GPL-3.0-only

import { randomUUID } from "node:crypto";
import fs from "node:fs/promises";
import path from "node:path";

export const MAX_IMDB_IMAGE_BYTES = 20 * 1024 * 1024;
export const IMDB_IMAGE_HOSTS = new Set([
  "m.media-amazon.com",
  "images-na.ssl-images-amazon.com",
]);

const MIME_EXTENSIONS = new Map([
  ["image/png", ".png"],
  ["image/jpeg", ".jpg"],
  ["image/webp", ".webp"],
  ["image/gif", ".gif"],
  ["image/avif", ".avif"],
]);

export class ImdbImageError extends Error {
  constructor(code, message = code) {
    super(message);
    this.name = "ImdbImageError";
    this.code = code;
  }
}

export function validateImdbImageUrl(value) {
  try {
    const url = new URL(value);
    if (
      url.protocol !== "https:" ||
      !IMDB_IMAGE_HOSTS.has(url.hostname.toLowerCase()) ||
      url.username ||
      url.password ||
      (url.port && url.port !== "443")
    ) return null;
    return url;
  } catch {
    return null;
  }
}

export function extensionForImageMime(type) {
  return MIME_EXTENSIONS.get(String(type).split(";")[0].trim().toLowerCase()) ?? null;
}

export function imageSignatureMatches(bytes, type) {
  const starts = (...values) => values.every((value, index) => bytes[index] === value);
  const ascii = (start, end) => new TextDecoder().decode(bytes.slice(start, end));
  switch (type) {
    case "image/png": return starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a);
    case "image/jpeg": return starts(0xff, 0xd8, 0xff);
    case "image/gif": return /^GIF8[79]a$/.test(ascii(0, 6));
    case "image/webp": return ascii(0, 4) === "RIFF" && ascii(8, 12) === "WEBP";
    case "image/avif": return ascii(4, 8) === "ftyp" && /avif|avis/.test(ascii(8, 16));
    default: return false;
  }
}

async function readLimited(response, maxBytes) {
  const header = response.headers.get("content-length");
  const declared = header === null ? null : Number(header);
  if (declared !== null && Number.isFinite(declared) && declared > maxBytes) {
    await response.body?.cancel();
    throw new ImdbImageError("too_large", `Image exceeds ${maxBytes} bytes`);
  }
  if (!response.body) throw new ImdbImageError("empty_body", "Image response has no body");

  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new ImdbImageError("too_large", `Image exceeds ${maxBytes} bytes`);
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  if (!size) throw new ImdbImageError("empty_body", "Image response is empty");
  return bytes;
}

export async function downloadImdbImage(rawUrl, {
  fetchImpl = globalThis.fetch,
  maxBytes = MAX_IMDB_IMAGE_BYTES,
  timeoutMs = 15000,
} = {}) {
  let url = validateImdbImageUrl(rawUrl);
  if (!url) throw new ImdbImageError("invalid_url", "URL must use HTTPS on an approved IMDb image host");

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    let response;
    for (let hop = 0; hop <= 3; hop++) {
      try {
        response = await fetchImpl(url, {
          method: "GET",
          redirect: "manual",
          signal: controller.signal,
          headers: { Accept: [...MIME_EXTENSIONS.keys()].join(", ") },
        });
      } catch (error) {
        if (error instanceof ImdbImageError) throw error;
        throw new ImdbImageError(controller.signal.aborted ? "timeout" : "network_error", "Image request failed");
      }

      if (![301, 302, 303, 307, 308].includes(response.status)) break;
      const location = response.headers.get("location");
      await response.body?.cancel();
      if (!location || hop === 3) throw new ImdbImageError("redirect_limit", "Image redirect limit exceeded");
      let next;
      try { next = validateImdbImageUrl(new URL(location, url).toString()); }
      catch { next = null; }
      if (!next) throw new ImdbImageError("redirect_blocked", "Image redirect left the approved HTTPS hosts");
      url = next;
    }

    if (!response?.ok) {
      await response?.body?.cancel();
      throw new ImdbImageError(`http_${response?.status ?? "error"}`, `Image server returned HTTP ${response?.status ?? "error"}`);
    }
    const type = (response.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
    if (!MIME_EXTENSIONS.has(type)) {
      await response.body?.cancel();
      throw new ImdbImageError("unsupported_mime", "Image response MIME type is not supported");
    }
    let bytes;
    try { bytes = await readLimited(response, maxBytes); }
    catch (error) {
      if (error instanceof ImdbImageError) throw error;
      throw new ImdbImageError(controller.signal.aborted ? "timeout" : "network_error", "Image response was interrupted");
    }
    if (!imageSignatureMatches(bytes, type)) throw new ImdbImageError("invalid_signature", "Image bytes do not match the declared MIME type");
    return { bytes, type, extension: MIME_EXTENSIONS.get(type), finalUrl: url.toString() };
  } finally {
    clearTimeout(timeout);
  }
}

function episodeBlocks(text) {
  const lines = text.split(/\r?\n/);
  const starts = lines.flatMap((line, index) => (/^Episode\s+\S+?:/.test(line.trim()) ? [index] : []));
  return starts.map((start, index) => ({ start, end: (starts[index + 1] ?? lines.length) - 1 }));
}

function fieldValue(lines, key) {
  const prefix = `${key}:`;
  const line = lines.find((value) => value.trimStart().toLowerCase().startsWith(prefix.toLowerCase()));
  return line === undefined ? "" : line.trimStart().slice(prefix.length).trim();
}

function matchingEpisodeBlock(text, episodeId) {
  if (!/^tt\d+$/.test(episodeId)) throw new ImdbImageError("invalid_episode_id", "Invalid IMDb episode ID");
  const lines = text.split(/\r?\n/);
  const matches = episodeBlocks(text).filter(({ start, end }) =>
    lines.slice(start + 1, end + 1).some((line) => /^IMDb ID:\s*tt\d+\s*$/i.test(line.trim()) && line.trim().split(/\s+/)[2] === episodeId),
  );
  if (matches.length !== 1) {
    throw new ImdbImageError(matches.length ? "duplicate_episode_id" : "episode_not_found", matches.length ? "IMDb episode ID is duplicated in output.txt" : "IMDb episode not found in output.txt");
  }
  return { lines, ...matches[0] };
}

export function getEpisodeImageRecord(text, episodeId) {
  const { lines, start, end } = matchingEpisodeBlock(text, episodeId);
  const block = lines.slice(start + 1, end + 1);
  const preview = fieldValue(block, "Preview");
  const sourceUrl = fieldValue(block, "Image Source URL") || (validateImdbImageUrl(preview) ? preview : "");
  return { preview, sourceUrl, status: fieldValue(block, "Image Status") };
}

export function updateEpisodeImageText(text, episodeId, updates, expectedSourceUrl) {
  const { lines, start, end } = matchingEpisodeBlock(text, episodeId);
  const block = lines.slice(start + 1, end + 1);
  if (expectedSourceUrl !== undefined) {
    const current = getEpisodeImageRecord(text, episodeId).sourceUrl;
    if (current !== expectedSourceUrl) throw new ImdbImageError("source_changed", "Episode image source changed during download");
  }

  const set = (key, value) => {
    if (value === undefined) return;
    const prefix = `${key}:`;
    let found = false;
    for (let index = 0; index < block.length; index++) {
      if (!block[index].trimStart().toLowerCase().startsWith(prefix.toLowerCase())) continue;
      if (!found) {
        block[index] = `${key}: ${value}`;
        found = true;
      } else {
        block.splice(index, 1);
        index--;
      }
    }
    if (!found) block.push(`${key}: ${value}`);
  };

  set("Preview", updates.preview);
  set("Image Source URL", updates.sourceUrl);
  set("Image Status", updates.status);
  lines.splice(start + 1, end - start, ...block);
  return lines.join(text.includes("\r\n") ? "\r\n" : "\n");
}

export async function updateEpisodeImageFile(file, episodeId, updates, expectedSourceUrl) {
  const current = await fs.readFile(file, "utf8");
  const next = updateEpisodeImageText(current, episodeId, updates, expectedSourceUrl);
  const temp = path.join(path.dirname(file), `.${path.basename(file)}.${randomUUID()}.tmp`);
  try {
    await fs.writeFile(temp, next, { encoding: "utf8", flag: "wx" });
    await fs.rename(temp, file);
  } catch (error) {
    await fs.rm(temp, { force: true }).catch(() => {});
    throw new ImdbImageError("output_write_failed", "Could not persist image status to output.txt");
  }
}

export function localEpisodeImagePath(episodeId, extension) {
  if (!/^tt\d+$/.test(episodeId) || ![...MIME_EXTENSIONS.values()].includes(extension)) {
    throw new ImdbImageError("invalid_image_path", "Invalid episode image path");
  }
  return `images/episodes/${episodeId}${extension}`;
}

export function isLocalEpisodeImage(value) {
  return /^images\/(?:episode-[1-9]\d*|episodes\/tt\d+)\.(?:png|jpe?g|webp|gif|avif)$/i.test(value ?? "");
}

export function countLocalEpisodeImages(rows) {
  return rows.filter((row) => isLocalEpisodeImage(row.preview)).length;
}

export async function writeEpisodeImageAtomically(target, bytes) {
  await fs.mkdir(path.dirname(target), { recursive: true });
  const temp = path.join(path.dirname(target), `.${path.basename(target)}.${randomUUID()}.part`);
  try {
    await fs.writeFile(temp, bytes, { flag: "wx" });
    // link() creates the final name exclusively, so a pre-existing file is
    // never silently replaced (including on Windows where rename replaces).
    await fs.link(temp, target);
    await fs.rm(temp, { force: true });
  } catch (error) {
    await fs.rm(temp, { force: true }).catch(() => {});
    if (error?.code === "EEXIST") {
      throw new ImdbImageError("filename_collision", "A file already exists for this IMDb episode image");
    }
    throw new ImdbImageError("image_write_failed", "Could not save the validated image file");
  }
}

export async function validateExistingEpisodeImage(file, extension, maxBytes = MAX_IMDB_IMAGE_BYTES) {
  const type = [...MIME_EXTENSIONS.entries()].find(([, ext]) => ext === extension)?.[0];
  if (!type) return false;
  try {
    const stat = await fs.stat(file);
    if (!stat.isFile() || stat.size < 1 || stat.size > maxBytes) return false;
    const bytes = new Uint8Array(await fs.readFile(file));
    return imageSignatureMatches(bytes, type);
  } catch {
    return false;
  }
}

/** Download and persist one IMDb episode image without rewriting unrelated review edits. */
export async function downloadAndRecordEpisodeImage({ outputFile, imagesDir, episodeId, fetchImpl = globalThis.fetch, maxBytes = MAX_IMDB_IMAGE_BYTES }) {
  const output = await fs.readFile(outputFile, "utf8");
  const record = getEpisodeImageRecord(output, episodeId);
  if (!record.sourceUrl) {
    await updateEpisodeImageFile(outputFile, episodeId, { status: "missing URL" });
    throw new ImdbImageError("missing_url", "This episode has no authorized IMDb image URL");
  }
  const sourceUrl = record.sourceUrl;
  await updateEpisodeImageFile(outputFile, episodeId, { status: "downloading" }, sourceUrl);
  try {
    const result = await downloadImdbImage(sourceUrl, { fetchImpl, maxBytes });
    const relativePath = localEpisodeImagePath(episodeId, result.extension);
    const episodeImagesDir = path.resolve(imagesDir, "episodes");
    await fs.mkdir(episodeImagesDir, { recursive: true });
    const target = path.resolve(episodeImagesDir, `${episodeId}${result.extension}`);
    if (path.dirname(target) !== episodeImagesDir) throw new ImdbImageError("invalid_image_path", "Image path escaped the import image directory");
    const current = getEpisodeImageRecord(await fs.readFile(outputFile, "utf8"), episodeId);
    if (current.sourceUrl !== sourceUrl) throw new ImdbImageError("source_changed", "Episode image source changed during download");
    if (!await validateExistingEpisodeImage(target, result.extension, maxBytes)) {
      // Preserve a corrupt prior file rather than silently overwriting it.
      try {
        await fs.lstat(target);
        const quarantine = `${target}.invalid-${randomUUID()}`;
        await fs.rename(target, quarantine);
      } catch (error) {
        if (error?.code !== "ENOENT") throw new ImdbImageError("quarantine_failed", "Could not preserve the invalid existing image");
      }
      await writeEpisodeImageAtomically(target, result.bytes);
    }
    await updateEpisodeImageFile(outputFile, episodeId, { preview: relativePath, sourceUrl, status: "downloaded" }, sourceUrl);
    return { path: relativePath, bytes: result.bytes.length, type: result.type, status: "downloaded" };
  } catch (error) {
    const code = error instanceof ImdbImageError ? error.code : "download_failed";
    await updateEpisodeImageFile(outputFile, episodeId, { status: `failed: ${code}` }, sourceUrl).catch(() => {});
    throw error;
  }
}
