const CHAPTER_LABEL = /^ch(?:apter)?\.?\s*/i;

function chapterUrl(value) {
  const raw = value.trim();
  if (!raw) return "";
  if (raw.startsWith("/")) return `https://comix.to${raw}`;
  const url = new URL(raw);
  if (url.protocol !== "https:" || url.hostname !== "comix.to") {
    throw new Error("Chapter links must be Comix URLs.");
  }
  return url.href;
}

function parseLine(line, lineNumber) {
  const delimiter = line.includes("|") ? "|" : line.includes("\t") ? "\t" : null;
  let fields;

  if (delimiter) {
    fields = line.split(delimiter).map((field) => field.trim());
  } else {
    const match = line.match(
      /^ch(?:apter)?\.?\s*([^\s·]+)(?:\s+([^·]+?))?(?:\s*·\s*\d+\s*·\s*.*)?$/i,
    );
    if (!match) {
      throw new Error(`Line ${lineNumber}: use "number | title" or paste a Comix chapter row.`);
    }
    fields = [match[1], "", "", match[2] ?? ""];
  }

  const number = (fields[0] ?? "").replace(CHAPTER_LABEL, "").trim();
  if (!number) throw new Error(`Line ${lineNumber}: chapter number is missing.`);

  const url = chapterUrl(fields[5] ?? "");
  const id = url.match(/\/(\d+)-chapter(?:-|$)/i)?.[1] ?? "";
  return {
    id,
    number,
    title: fields[1] ?? "",
    language: fields[2] ?? "",
    group: fields[3] ?? "",
    release_date: fields[4] ?? "",
    url,
    page_count: null,
  };
}

function isRelativeTime(value) {
  return /^(?:just now|\d+\s*(?:s|m|h|d|w|mo|y|seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s*ago)$/i.test(value.trim());
}

function isSeparator(value) {
  return /^[·•]+$/.test(value.trim());
}

function skipRowMetadata(lines, index) {
  while (isSeparator(lines[index] ?? "")) index += 1;
  if (/^\d+$/.test(lines[index] ?? "")) index += 1;
  while (isSeparator(lines[index] ?? "")) index += 1;
  if (isRelativeTime(lines[index] ?? "")) index += 1;
  return index;
}

export function parseComixChapterRows(text) {
  const rawText = String(text ?? "").trim();
  if (/^(?:\{|\[)/.test(rawText)) {
    let payload;
    try {
      payload = JSON.parse(rawText);
    } catch {
      throw new Error("The pasted JSON is invalid. Paste Comix chapter rows or JSON containing a chapters array.");
    }
    const records = Array.isArray(payload) ? payload : payload?.chapters;
    if (!Array.isArray(records)) {
      throw new Error("That JSON has no chapter list. The Comix thread/title response contains metadata, not chapters; paste rows from the chapter list.");
    }
    if (!records.length) throw new Error("The pasted JSON contains no chapter records.");
    return records.map((record, index) => {
      if (!record || typeof record !== "object" || Array.isArray(record)) {
        throw new Error(`Chapter ${index + 1} must be a JSON object.`);
      }
      const number = String(record.number ?? "").trim();
      if (!number) throw new Error(`Chapter ${index + 1} is missing its number.`);
      const url = chapterUrl(String(record.url ?? ""));
      return {
        id: String(record.id ?? ""),
        number,
        title: String(record.title ?? ""),
        language: String(record.language ?? record.lang ?? ""),
        group: String(record.group ?? record.group_name ?? ""),
        release_date: String(record.release_date ?? ""),
        url,
        page_count: record.page_count ?? null,
      };
    });
  }

  const lines = rawText
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  if (!lines.length) throw new Error("Paste at least one Comix chapter row.");
  const rows = [];
  for (let index = 0; index < lines.length; index += 1) {
    let line = lines[index];
    const heading = line.replace(/^#+\s*/, "").replace(/\s+/g, " ").trim().toLowerCase();
    if (/^(?:chapters?|volumes?|dates?|languages?|groups?)$/.test(heading)
        || heading === "all groups" || heading.startsWith("search chapter")
        || heading.replace(/\s/g, "") === "chaptervolumedate" || isSeparator(line)) continue;

    const markdownRow = line.match(/^\s*[-*]\s*\[([^\]]+)\]\(([^)]+)\)\[([^\]]+)\]\(([^)]+)\).*$/);
    if (markdownRow) {
      const number = markdownRow[1].replace(CHAPTER_LABEL, "").trim();
      if (!number) throw new Error(`Line ${index + 1}: chapter number is missing.`);
      const url = chapterUrl(markdownRow[2]);
      rows.push({
        id: url.match(/\/(\d+)-chapter(?:-|$)/i)?.[1] ?? "",
        number,
        title: "",
        language: "",
        group: markdownRow[3].trim(),
        release_date: "",
        url,
        page_count: null,
      });
      continue;
    }

    const standaloneChapter = line.match(/^ch(?:apter)?\.?\s*([^\s·]+)\s*$/i);
    if (standaloneChapter) {
      const next = lines[index + 1] ?? "";
      let group = "";
      if (next.includes("·")) {
        group = next.split("·", 1)[0].trim();
        index += 1;
        index = skipRowMetadata(lines, index + 1) - 1;
      } else if (next && !/^ch(?:apter)?\.?\s*/i.test(next)
          && !next.includes("|") && !next.includes("\t")
          && !/^\d+$/.test(next) && !isRelativeTime(next)) {
        group = next;
        index += 1;
        index = skipRowMetadata(lines, index + 1) - 1;
      }
      line = `${line} ${group}`.trim();
    }

    rows.push(parseLine(line, index + 1));
  }
  if (!rows.length) throw new Error("Paste at least one Comix chapter row.");
  return rows;
}

export function buildComixPayload({ title, url, rows, complete }) {
  const titleName = String(title ?? "").trim();
  if (!titleName) throw new Error("Enter the Comix title.");

  let titleUrl;
  try {
    const rawUrl = String(url ?? "").trim();
    if (!rawUrl) throw new Error("empty url");
    const normalizedUrl = /^https?:\/\//i.test(rawUrl)
      ? rawUrl
      : `https://comix.to/${rawUrl.replace(/^\/+/, "").startsWith("title/")
        ? rawUrl.replace(/^\/+/, "")
        : `title/${rawUrl.replace(/^\/+/, "")}`}`;
    titleUrl = new URL(normalizedUrl);
  } catch {
    throw new Error("Enter a Comix title URL or slug.");
  }
  if (titleUrl.protocol !== "https:" || titleUrl.hostname !== "comix.to"
      || !titleUrl.pathname.startsWith("/title/") || titleUrl.pathname.split("/").filter(Boolean).length < 2) {
    throw new Error("Use a Comix title URL or slug from comix.to.");
  }

  return {
    source: "comix",
    title: { name: titleName, url: titleUrl.href },
    complete: complete === true,
    chapters: parseComixChapterRows(rows),
  };
}
