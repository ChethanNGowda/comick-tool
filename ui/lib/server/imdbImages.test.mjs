import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {
  downloadAndRecordEpisodeImage,
  downloadImdbImage,
  getEpisodeImageRecord,
  localEpisodeImagePath,
  updateEpisodeImageText,
  countLocalEpisodeImages,
  ImdbImageError,
  writeEpisodeImageAtomically,
} from "./imdbImages.mjs";

const PNG = Uint8Array.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const source = "https://m.media-amazon.com/images/test.jpg";
const episodeText = (id = "tt1234567") => `Episode 1: (main)\nEnglish Title: Existing title edit\nDescription: Keep this description\nPreview: ${source}\nImage Source URL: ${source}\nImage Status: remote preview\nIMDb ID: ${id}\nSource: https://www.imdb.com/title/${id}/\n`;
const imageResponse = (bytes = PNG, type = "image/png") => new Response(bytes, { status: 200, headers: { "content-type": type, "content-length": String(bytes.length) } });

test("accepts a valid IMDb image and stores it with actual MIME extension and episode provenance", async (t) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "cd-imdb-image-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const outputFile = path.join(dir, "output.txt");
  const imagesDir = path.join(dir, "images");
  await fs.writeFile(outputFile, episodeText());
  const result = await downloadAndRecordEpisodeImage({ outputFile, imagesDir, episodeId: "tt1234567", fetchImpl: async () => imageResponse() });
  assert.equal(result.path, "images/episodes/tt1234567.png");
  assert.deepEqual([...await fs.readFile(path.join(imagesDir, "tt1234567.png"))], [...PNG]);
  const output = await fs.readFile(outputFile, "utf8");
  assert.match(output, /Preview: images\/episodes\/tt1234567\.png/);
  assert.equal(getEpisodeImageRecord(output, "tt1234567").status, "downloaded");
  assert.match(output, /English Title: Existing title edit/);
  assert.match(output, /Description: Keep this description/);
});

test("allows only approved HTTPS hosts and blocks redirects outside them", async () => {
  await assert.rejects(downloadImdbImage("http://m.media-amazon.com/a", { fetchImpl: async () => imageResponse() }), { code: "invalid_url" });
  await assert.rejects(downloadImdbImage("https://example.com/a", { fetchImpl: async () => imageResponse() }), { code: "invalid_url" });
  await assert.rejects(downloadImdbImage(source, { fetchImpl: async () => new Response(null, { status: 302, headers: { location: "https://example.com/evil" } }) }), { code: "redirect_blocked" });
});

test("validates response MIME, signature, and streamed size", async () => {
  await assert.rejects(downloadImdbImage(source, { fetchImpl: async () => imageResponse(PNG, "text/html") }), { code: "unsupported_mime" });
  await assert.rejects(downloadImdbImage(source, { fetchImpl: async () => imageResponse(Uint8Array.from([1, 2, 3])) }), { code: "invalid_signature" });
  await assert.rejects(downloadImdbImage(source, { maxBytes: 4, fetchImpl: async () => imageResponse(PNG) }), { code: "too_large" });
});

test("follows an approved redirect and uses the final image format", async () => {
  let calls = 0;
  const result = await downloadImdbImage(source, { fetchImpl: async () => {
    calls++;
    return calls === 1
      ? new Response(null, { status: 302, headers: { location: "https://images-na.ssl-images-amazon.com/redirect" } })
      : imageResponse(PNG);
  } });
  assert.equal(calls, 2);
  assert.equal(result.extension, ".png");
});

test("failed download status persists and a retry preserves review edits", async (t) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "cd-imdb-retry-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const outputFile = path.join(dir, "output.txt");
  await fs.writeFile(outputFile, episodeText());
  await assert.rejects(downloadAndRecordEpisodeImage({ outputFile, imagesDir: path.join(dir, "images"), episodeId: "tt1234567", fetchImpl: async () => { throw new Error("offline"); } }));
  assert.match((await fs.readFile(outputFile, "utf8")), /Image Status: failed: network_error/);
  await downloadAndRecordEpisodeImage({ outputFile, imagesDir: path.join(dir, "images"), episodeId: "tt1234567", fetchImpl: async () => imageResponse() });
  const final = await fs.readFile(outputFile, "utf8");
  assert.match(final, /English Title: Existing title edit/);
  assert.match(final, /Description: Keep this description/);
  assert.equal(getEpisodeImageRecord(final, "tt1234567").status, "downloaded");
});

test("a missing source is reported and persisted without damaging episode fields", async (t) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "cd-imdb-missing-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const outputFile = path.join(dir, "output.txt");
  await fs.writeFile(outputFile, episodeText().replace(`Preview: ${source}\nImage Source URL: ${source}\nImage Status: remote preview\n`, "Image Status: missing URL\n"));
  await assert.rejects(downloadAndRecordEpisodeImage({ outputFile, imagesDir: path.join(dir, "images"), episodeId: "tt1234567", fetchImpl: async () => imageResponse() }), { code: "missing_url" });
  const saved = await fs.readFile(outputFile, "utf8");
  assert.match(saved, /Image Status: missing URL/);
  assert.match(saved, /English Title: Existing title edit/);
});

test("updates only the requested episode block and rejects duplicate IDs", () => {
  const text = `${episodeText()}\n${episodeText("tt7654321")}`;
  const changed = updateEpisodeImageText(text, "tt1234567", { status: "downloading" }, source);
  assert.match(changed, /Image Status: downloading/);
  assert.equal(getEpisodeImageRecord(changed, "tt7654321").status, "remote preview");
  assert.throws(() => getEpisodeImageRecord(`${text}${episodeText()}`, "tt1234567"), { code: "duplicate_episode_id" });
  assert.throws(() => localEpisodeImagePath("../../escape", ".png"), { code: "invalid_image_path" });
});

test("the local image counter reaches 14/14 only for local episode paths", () => {
  const rows = Array.from({ length: 14 }, (_, index) => ({ preview: `images/episodes/tt${1000000 + index}.webp` }));
  rows[13].preview = source;
  assert.equal(countLocalEpisodeImages(rows), 13);
  rows[13].preview = "images/episodes/tt1000013.webp";
  assert.equal(countLocalEpisodeImages(rows), 14);
});

test("deterministic image writes never overwrite an existing file", async (t) => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "cd-imdb-collision-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const target = path.join(dir, "tt1234567.png");
  await fs.writeFile(target, "preserve existing file");
  await assert.rejects(writeEpisodeImageAtomically(target, PNG), { code: "filename_collision" });
  assert.equal(await fs.readFile(target, "utf8"), "preserve existing file");
});

