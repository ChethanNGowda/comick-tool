// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

export const EPISODE_TYPES = ["main", "recap", "filler"] as const;
export type EpisodeType = (typeof EPISODE_TYPES)[number];

export type InputSummary = {
  series: string;
  season: string | null;
  count: number;
  first: string;
  last: string;
};

export type InputParse =
  | { state: "empty" }
  | { state: "invalid"; message: string }
  | { state: "ok"; summary: InputSummary };

export type ImdbInputSummary = {
  seriesId: string;
  series: string;
  seriesImage: string | null;
  seriesRuntimeEstimate: string | null;
  seasons: string[];
  count: number;
  previewCount: number;
  estimatedRuntimeCount: number;
  first: string;
  last: string;
  missingRuntime: number;
  missingDate: number;
  missingDescription: number;
};

export type ImdbInputParse =
  | { state: "empty" }
  | { state: "invalid"; message: string }
  | { state: "ok"; summary: ImdbInputSummary; sanitized: string };

const object = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;

const plainText = (value: unknown): string => {
  if (typeof value === "string" || typeof value === "number") return String(value).trim();
  const record = object(value);
  const candidate = record?.text ?? record?.plainText;
  return typeof candidate === "string" ? candidate.trim() : "";
};

/** Parse the user-supplied IMDb pageProps response without retaining its request context. */
export function parseImdbInput(text: string): ImdbInputParse {
  if (!text.trim()) return { state: "empty" };

  let root: unknown;
  try {
    root = JSON.parse(text);
  } catch (error) {
    return { state: "invalid", message: `Not valid JSON. ${(error as Error).message}` };
  }

  const pageProps = object(object(root)?.pageProps);
  const content = object(pageProps?.contentData);
  if (!content) return { state: "invalid", message: "Expected pageProps.contentData in the pasted IMDb response." };

  const entity = object(content.entityMetadata) ?? object(object(content.data)?.title);
  const section = object(content.section);
  const episodeSection = object(section?.episodes);
  const items = episodeSection?.items;
  if (!Array.isArray(items) || items.length === 0) {
    return { state: "invalid", message: "No episodes found at pageProps.contentData.section.episodes.items. Copy a series page response that contains episode items." };
  }

  const seriesId = plainText(entity?.id) || plainText(object(entity?.meta)?.canonicalId);
  const series = plainText(entity?.titleText) || plainText(entity?.originalTitleText);
  const primaryImage = object(entity?.primaryImage);
  const seriesImage = typeof primaryImage?.url === "string" && primaryImage.url.startsWith("https://m.media-amazon.com/") ? primaryImage.url : null;
  const seriesRuntime = object(entity?.runtime)?.seconds;
  const seriesRuntimeSeconds = typeof seriesRuntime === "number" && Number.isFinite(seriesRuntime) && seriesRuntime > 0 ? seriesRuntime : null;
  const seriesRuntimeEstimate = seriesRuntimeSeconds === null
    ? null
    : `${Math.floor(seriesRuntimeSeconds / 60)}:${String(Math.floor(seriesRuntimeSeconds % 60)).padStart(2, "0")}`;
  if (!/^tt\d+$/.test(seriesId)) return { state: "invalid", message: "The IMDb series ID is missing or invalid." };
  if (!series) return { state: "invalid", message: "The IMDb series title is missing." };

  const safeItems: Record<string, unknown>[] = [];
  const problems: string[] = [];
  for (const [index, raw] of items.entries()) {
    const item = object(raw);
    const id = plainText(item?.id);
    const number = plainText(item?.episode);
    const title = plainText(item?.titleText);
    if (!item || !/^tt\d+$/.test(id) || !number || !title) {
      problems.push(`Episode item ${index + 1} needs a valid IMDb ID, episode number and title.`);
      continue;
    }

    const date = object(item.releaseDate);
    const image = object(item.image);
    const runtime = object(item.runtime);
    const runtimeSeconds = typeof item.runtime === "number" ? item.runtime : runtime?.seconds;
    const imageUrl = typeof image?.url === "string" && image.url.startsWith("https://m.media-amazon.com/") ? image.url : "";
    safeItems.push({
      id,
      type: plainText(item.type) || "tvEpisode",
      season: plainText(item.season),
      episode: number,
      titleText: title,
      releaseDate: date ? { year: date.year, month: date.month, day: date.day } : null,
      runtime: typeof runtimeSeconds === "number" && Number.isFinite(runtimeSeconds) && runtimeSeconds > 0 ? { seconds: runtimeSeconds } : null,
      plot: plainText(item.plot),
      image: imageUrl ? { url: imageUrl } : null,
    });
  }
  if (problems.length) return { state: "invalid", message: problems.slice(0, 3).join(" ") };

  const seasons = [...new Set(safeItems.map((item) => String(item.season ?? "")).filter(Boolean))].sort((a, b) => Number(a) - Number(b));
  const missing = (key: string) => safeItems.filter((item) => !item[key]).length;
  const sanitized = JSON.stringify({
    pageProps: {
      contentData: {
        entityMetadata: {
          id: seriesId,
          titleText: { text: series },
          primaryImage: seriesImage ? { url: seriesImage } : null,
          runtime: seriesRuntimeSeconds === null ? null : { seconds: seriesRuntimeSeconds },
        },
        section: { episodes: { items: safeItems } },
      },
    },
  }, null, 2);

  return {
    state: "ok",
    summary: {
      seriesId,
      series,
      seriesImage,
      seriesRuntimeEstimate,
      seasons,
      count: safeItems.length,
      previewCount: safeItems.filter((item) => !!object(item.image)?.url).length,
      estimatedRuntimeCount: seriesRuntimeSeconds === null ? 0 : safeItems.filter((item) => !item.runtime).length,
      first: plainText(safeItems[0].episode),
      last: plainText(safeItems[safeItems.length - 1].episode),
      missingRuntime: missing("runtime"),
      missingDate: safeItems.filter((item) => !item.releaseDate || !object(item.releaseDate)?.year || !object(item.releaseDate)?.month || !object(item.releaseDate)?.day).length,
      missingDescription: missing("plot"),
    },
    sanitized,
  };
}

/** What the pasted Crunchyroll response holds, without showing all of it. */
export function parseCrunchyrollInput(text: string): InputParse {
  if (!text.trim()) return { state: "empty" };

  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch (error) {
    // The engine's message names the position, which is what someone who
    // pasted half a response needs to see.
    return { state: "invalid", message: `Not valid JSON. ${(error as Error).message}` };
  }

  const data = (body as { data?: unknown } | null)?.data;
  if (!Array.isArray(data) || data.length === 0) {
    return { state: "invalid", message: "Valid JSON, but there are no episodes under data. Copy the response of the season episodes request." };
  }

  const episodes = data as Array<Record<string, unknown>>;
  const missing = episodes.findIndex((e) => !e || typeof e !== "object" || e.episode === undefined);
  if (missing !== -1) {
    return { state: "invalid", message: `Entry ${missing + 1} of data has no episode number, so this isn't a season episodes response.` };
  }

  const first = episodes[0];
  const last = episodes[episodes.length - 1];
  return {
    state: "ok",
    summary: {
      series: String(first.series_title ?? "Unknown series"),
      season: first.season_title ? String(first.season_title) : null,
      count: episodes.length,
      first: String(first.episode),
      last: String(last.episode),
    },
  };
}

export type EpisodeRow = {
  /** Which header this is, counting from the top. Used to rewrite just that line. */
  index: number;
  number: string;
  /** Kept as written so a typo in the file shows up instead of vanishing. */
  type: string;
  title: string;
  aired: string | null;
  preview: string | null;
  runtimeSource: string | null;
  imdbId: string | null;
  imageStatus: string | null;
  imageSourceUrl: string | null;
};

// Same patterns as upload_episodes.py, so what we show is what it will read.
const HEADER = /^Episode\s+(\S+?):\s*(?:\(\s*(\w+)\s*\))?\s*$/;
const FIELD = /^([A-Za-z][A-Za-z ()]*?):(?:\s(.*))?$/;

export function parseEpisodes(text: string): EpisodeRow[] {
  const rows: EpisodeRow[] = [];
  let current: EpisodeRow | null = null;
  let hasEnglish = false;

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    const header = HEADER.exec(line);
    if (header) {
      current = { index: rows.length, number: header[1], type: (header[2] ?? "main").toLowerCase(), title: "", aired: null, preview: null, runtimeSource: null, imdbId: null, imageStatus: null, imageSourceUrl: null };
      hasEnglish = false;
      rows.push(current);
      continue;
    }
    if (!current) continue;

    const field = FIELD.exec(line);
    if (!field) continue;
    const key = field[1].trim();
    const value = (field[2] ?? "").trim();
    if (key.toLowerCase() === "aired") current.aired = value || null;
    else if (key.toLowerCase() === "preview") current.preview = value || null;
    else if (key.toLowerCase() === "runtime source") current.runtimeSource = value || null;
    else if (key.toLowerCase() === "imdb id") current.imdbId = /^tt\d+$/.test(value) ? value : null;
    else if (key.toLowerCase() === "image status") current.imageStatus = value || null;
    else if (key.toLowerCase() === "image source url") current.imageSourceUrl = value || null;
    else if (/ title$/i.test(key) && value) {
      // English wins, otherwise the first title the file has.
      const english = /^english title$/i.test(key);
      if (english || (!hasEnglish && !current.title)) current.title = value;
      if (english) hasEnglish = true;
    }
  }
  for (const row of rows) {
    if (!row.imageSourceUrl && row.preview && /^https:\/\/(?:m\.media-amazon\.com|images-na\.ssl-images-amazon\.com)\//i.test(row.preview)) row.imageSourceUrl = row.preview;
  }
  return rows;
}

/**
 * Change one episode's type by rewriting only its header line. Everything
 * else in the file, line endings included, stays exactly as it was.
 */
export function setEpisodeType(text: string, index: number, type: EpisodeType): string {
  let seen = -1;
  return text.replace(/^(Episode[ \t]+\S+?:)[ \t]*(?:\([ \t]*\w+[ \t]*\))?[ \t]*$/gm, (match, head: string) =>
    ++seen === index ? `${head} (${type})` : match,
  );
}

export function isEpisodeType(value: string): value is EpisodeType {
  return (EPISODE_TYPES as readonly string[]).includes(value);
}

/** Title languages upload_episodes.py knows, in the casing the formatter writes. */
export const TITLE_LANGUAGES = [
  "English",
  "Japanese",
  "Romaji",
  "German",
  "Spanish (Latin America)",
  "Spanish (Spain)",
  "French",
  "Italian",
  "Portuguese (Brazil)",
  "Russian",
  "Arabic",
  "Hindi",
  "Indonesian",
  "Malay",
  "Thai",
  "Vietnamese",
  "Chinese (Simplified)",
  "Chinese (Traditional)",
] as const;

export type EpisodeDetails = {
  number: string;
  type: string;
  titles: { language: string; value: string }[];
  duration: string;
  aired: string;
  description: string;
  preview: string;
  source: string;
  /** Fields we don't edit, carried through so a save never drops them. */
  extra: { key: string; value: string }[];
};

const KNOWN = ["duration", "aired", "description", "preview", "source"] as const;
type Known = (typeof KNOWN)[number];

type Block = { start: number; end: number };

function splitLines(text: string) {
  return { lines: text.split(/\r?\n/), eol: text.includes("\r\n") ? "\r\n" : "\n" };
}

/**
 * Where each episode sits in the file: its header line up to the last
 * non blank line before the next header. Blank lines between episodes stay
 * outside the block so a rewrite keeps the spacing.
 */
function findBlocks(lines: string[]): Block[] {
  const starts = lines.flatMap((line, i) => (HEADER.test(line.trim()) ? [i] : []));
  return starts.map((start, n) => {
    let end = (starts[n + 1] ?? lines.length) - 1;
    while (end > start && !lines[end].trim()) end--;
    return { start, end };
  });
}

/** The raw text of one episode, for noticing it changed underneath an edit. */
export function episodeBlockText(text: string, index: number): string | null {
  const { lines } = splitLines(text);
  const block = findBlocks(lines)[index];
  return block ? lines.slice(block.start, block.end + 1).join("\n") : null;
}

/** Everything in one episode, read the way upload_episodes.parse_output reads it. */
export function readEpisode(text: string, index: number): EpisodeDetails | null {
  const { lines } = splitLines(text);
  const block = findBlocks(lines)[index];
  if (!block) return null;

  const header = HEADER.exec(lines[block.start].trim())!;
  const details: EpisodeDetails = {
    number: header[1],
    type: (header[2] ?? "main").toLowerCase(),
    titles: [],
    duration: "",
    aired: "",
    description: "",
    preview: "",
    source: "",
    extra: [],
  };

  // A line that isn't a field continues the one before it, same as the
  // uploader, so hand wrapped descriptions come through whole.
  let append: ((more: string) => void) | null = null;
  for (const raw of lines.slice(block.start + 1, block.end + 1)) {
    const line = raw.trim();
    if (!line) continue;
    const field = FIELD.exec(line);
    if (!field) {
      append?.(line);
      continue;
    }
    const key = field[1].trim();
    const value = (field[2] ?? "").trim();
    const lower = key.toLowerCase();
    if (lower.endsWith(" title")) {
      const title = { language: key.slice(0, -" title".length).trim(), value };
      details.titles.push(title);
      append = (more) => (title.value = `${title.value} ${more}`.trim());
    } else if ((KNOWN as readonly string[]).includes(lower)) {
      const k = lower as Known;
      details[k] = value;
      append = (more) => (details[k] = `${details[k]} ${more}`.trim());
    } else {
      const entry = { key, value };
      details.extra.push(entry);
      append = (more) => (entry.value = `${entry.value} ${more}`.trim());
    }
  }
  return details;
}

// Every value has to stay on one line, or a pasted line break could start
// what the uploader reads as a new field.
const flat = (value: string) => value.replace(/\s+/g, " ").trim();

function renderEpisode(d: EpisodeDetails): string[] {
  const out = [`Episode ${flat(d.number)}: (${d.type})`];
  for (const t of d.titles) out.push(`${t.language} Title: ${flat(t.value)}`.trimEnd());
  // Same order format_episodes.py writes.
  out.push(`Duration: ${flat(d.duration)}`.trimEnd());
  out.push(`Aired: ${flat(d.aired)}`.trimEnd());
  out.push(`Description: ${flat(d.description)}`.trimEnd());
  if (flat(d.preview)) out.push(`Preview: ${flat(d.preview)}`);
  if (flat(d.source)) out.push(`Source: ${flat(d.source)}`);
  for (const e of d.extra) {
    const value = e.key.toLowerCase() === "image status" && /^images\/(?:episode-[1-9]\d*|episodes\/tt\d+)\.(?:png|jpe?g|webp|gif|avif)$/i.test(flat(d.preview))
      ? (flat(d.preview).startsWith("images/episodes/") ? "downloaded" : "local upload")
      : e.value;
    out.push(`${e.key}: ${flat(value)}`.trimEnd());
  }
  return out;
}

/** Swap one episode for new details. Nothing outside its lines changes. */
export function writeEpisode(text: string, index: number, details: EpisodeDetails): string {
  const { lines, eol } = splitLines(text);
  const block = findBlocks(lines)[index];
  if (!block) throw new Error(`Episode ${index + 1} isn't in the file anymore`);
  lines.splice(block.start, block.end - block.start + 1, ...renderEpisode(details));
  return lines.join(eol);
}

const NUMBER = /^\d{1,4}(\.\d)?$/;
const LINK_IN_TEXT = /https?:\/\/|www\./i;

function durationSeconds(text: string): number | null {
  const parts = text.split(":");
  if (parts.length < 2 || parts.length > 3 || !parts.every((p) => /^\d+$/.test(p))) return null;
  const [h, m, s] = (parts.length === 2 ? ["0", ...parts] : parts).map(Number);
  if (m > 59 || s > 59 || h > 24) return null;
  return h * 3600 + m * 60 + s;
}

function realDate(text: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const [y, m, d] = text.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d;
}

export type EpisodeProblems = Partial<Record<"number" | "type" | "titles" | "duration" | "aired" | "description" | "source", string>> & {
  /** Per title row, by position. */
  title?: Record<number, string>;
  preview?: string;
};

/**
 * The checks upload_episodes.validate runs, so anything saved here is
 * something the uploader will take. `otherNumbers` are the rest of the
 * file's episodes, for catching a duplicate.
 */
export function checkEpisode(d: EpisodeDetails, otherNumbers: string[], requireLocalPreview = false): EpisodeProblems {
  const problems: EpisodeProblems = {};
  const number = flat(d.number);
  if (!NUMBER.test(number)) problems.number = "0 to 9999, with at most one decimal, like 12 or 12.5";
  else if (otherNumbers.some((n) => Number(n) === Number(number))) problems.number = `Episode ${number} is already in the file`;

  if (!isEpisodeType(d.type)) problems.type = "Pick main, recap or filler";

  const title: Record<number, string> = {};
  const seen = new Set<string>();
  d.titles.forEach((t, i) => {
    const language = t.language.toLowerCase();
    if (!TITLE_LANGUAGES.some((l) => l.toLowerCase() === language) && language !== "japanese (romaji)") {
      title[i] = `The uploader doesn't know the language "${t.language}"`;
    } else if (flat(t.value) && seen.has(language)) {
      title[i] = "Only one title per language";
    } else if (flat(t.value).length > 255) {
      title[i] = `${flat(t.value).length} of 255 characters`;
    }
    if (flat(t.value)) seen.add(language);
  });
  if (Object.keys(title).length) problems.title = title;
  if (!d.titles.some((t) => t.language.toLowerCase() === "english" && flat(t.value))) problems.titles = "An English title is required";

  const seconds = durationSeconds(flat(d.duration));
  if (seconds === null || seconds < 1 || seconds > 86400) problems.duration = "Like 23:40 or 1:02:05, up to 24:00:00";

  if (!realDate(flat(d.aired))) problems.aired = "A real date as yyyy-mm-dd";

  const description = flat(d.description);
  if (description.length > 10000) problems.description = `${description.length} of 10,000 characters`;
  else if (LINK_IN_TEXT.test(description)) problems.description = "ComicK doesn't allow links in descriptions";

  const source = flat(d.source);
  if (source && !/^https?:\/\/\S+$/i.test(source)) problems.source = "A full link starting with http:// or https://";

  if (requireLocalPreview) {
    const preview = flat(d.preview);
    if (!preview || /^https?:\/\//i.test(preview)) problems.preview = "Choose an authorized local image for every episode";
    else if (!/^images\/(?:episode-[1-9]\d*|episodes\/tt\d+)\.(?:png|jpe?g|webp|gif|avif)$/i.test(preview)) problems.preview = "Use the uploaded episode image";
  }

  return problems;
}

export const hasProblems = (p: EpisodeProblems) => Object.keys(p).length > 0;
