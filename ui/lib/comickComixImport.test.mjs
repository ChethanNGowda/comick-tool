import assert from "node:assert/strict";
import test from "node:test";
import { buildComixPayload, parseComixChapterRows } from "./comickComixImport.mjs";

test("parses copied Comix chapter rows and retains their scan group", () => {
  const chapters = parseComixChapterRows(
    "Ch.54 EZManga · 8 · 17h ago\nCh.53 Nyx Scans · 7 · 1w ago",
  );
  assert.deepEqual(chapters.map(({ number, group }) => ({ number, group })), [
    { number: "54", group: "EZManga" },
    { number: "53", group: "Nyx Scans" },
  ]);
});

test("parses Comix rows copied with group, vote count, and age on separate lines", () => {
  const chapters = parseComixChapterRows(
    "Ch.54\nEZManga\n8\n17h ago\nCh.53\nNyx Scans · 7 · 1w ago\nCh.52\nRokari Comics · 4\n3w ago",
  );
  assert.deepEqual(chapters.map(({ number, group }) => ({ number, group })), [
    { number: "54", group: "EZManga" },
    { number: "53", group: "Nyx Scans" },
    { number: "52", group: "Rokari Comics" },
  ]);
});

test("parses Comix Markdown chapter and group links and skips copied headings", () => {
  const chapters = parseComixChapterRows([
    "## Chapters",
    "All groups",
    "ChapterVolumeDate",
    "- [Ch.54](https://comix.to/title/example/11934175-chapter-54)[EZManga](https://comix.to/groups/9368)·8·17h ago",
    "- [Ch.53](https://comix.to/title/example/11933379-chapter-53)[Nyx Scans](https://comix.to/groups/9349)·7·1w ago",
  ].join("\n"));
  assert.deepEqual(chapters.map(({ number, group, id }) => ({ number, group, id })), [
    { number: "54", group: "EZManga", id: "11934175" },
    { number: "53", group: "Nyx Scans", id: "11933379" },
  ]);
});

test("parses Comix plain-text rows with search/header lines and separated metadata", () => {
  const chapters = parseComixChapterRows([
    "Chapters",
    "Search chapter…",
    "All groups",
    "Chapter",
    "Volume",
    "Date",
    "Ch.54",
    "EZManga",
    "·",
    "8",
    "·",
    "17h ago",
    "Ch.53",
    "Nyx Scans",
    "·",
    "7",
    "·",
    "1w ago",
  ].join("\n"));
  assert.deepEqual(chapters.map(({ number, group }) => ({ number, group })), [
    { number: "54", group: "EZManga" },
    { number: "53", group: "Nyx Scans" },
  ]);
});

test("parses delimited source values and preserves decimal numbering", () => {
  const [chapter] = parseComixChapterRows(
    "1.5 | Side story | en | Group A | 2025-01-02 | /title/example/123-chapter-1.5",
  );
  assert.equal(chapter.number, "1.5");
  assert.equal(chapter.title, "Side story");
  assert.equal(chapter.group, "Group A");
  assert.equal(chapter.id, "123");
  assert.equal(chapter.url, "https://comix.to/title/example/123-chapter-1.5");
});

test("rejects malformed rows and non-Comix URLs", () => {
  assert.throws(() => parseComixChapterRows("not a chapter"), /Line 1/);
  assert.throws(
    () => parseComixChapterRows("1 | One | en | Group | 2025-01-01 | https://example.com/chapter"),
    /Comix URLs/,
  );
});

test("explains that Comix thread JSON does not contain chapter records", () => {
  assert.throws(
    () => parseComixChapterRows(JSON.stringify({ status: "ok", result: { thread: { id: 42196 } } })),
    /no chapter list/,
  );
});

test("accepts JSON that contains an actual chapter list", () => {
  const [chapter] = parseComixChapterRows(JSON.stringify({
    chapters: [{ id: "123", number: "1.5", title: "Side story", lang: "en" }],
  }));
  assert.equal(chapter.id, "123");
  assert.equal(chapter.number, "1.5");
  assert.equal(chapter.language, "en");
});

test("builds source payload and preserves the explicit coverage flag", () => {
  const payload = buildComixPayload({
    title: "Manga",
    url: "example-manga",
    rows: "Ch.1 Group A · 2 · yesterday",
    complete: false,
  });
  assert.equal(payload.source, "comix");
  assert.equal(payload.title.name, "Manga");
  assert.equal(payload.title.url, "https://comix.to/title/example-manga");
  assert.equal(payload.complete, false);
  assert.equal(payload.chapters.length, 1);
});
