import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { clearTemporaryImageFolder } from "./tempImageCleanup.mjs";

test("clears nested temporary images without touching other files or another importer", async (t) => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "cd-image-reset-"));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const imdbImages = path.join(root, "imdb-importer", "data", "images");
  const otherImages = path.join(root, "crunchyroll-importer", "data", "images");
  await fs.mkdir(path.join(imdbImages, "episodes"), { recursive: true });
  await fs.mkdir(otherImages, { recursive: true });
  await fs.writeFile(path.join(imdbImages, "episodes", "tt1234567.png"), "image");
  await fs.writeFile(path.join(imdbImages, "episodes", ".tt1234568.jpg.abcdef.part"), "partial");
  await fs.writeFile(path.join(imdbImages, "notes.txt"), "preserve");
  await fs.writeFile(path.join(otherImages, "episode-1.png"), "other importer");

  const removed = clearTemporaryImageFolder(imdbImages);
  assert.equal(removed.length, 2);
  assert.equal(await fs.readFile(path.join(imdbImages, "notes.txt"), "utf8"), "preserve");
  assert.equal(await fs.readFile(path.join(otherImages, "episode-1.png"), "utf8"), "other importer");
  await assert.rejects(fs.stat(path.join(imdbImages, "episodes", "tt1234567.png")));
});

test("refuses to recurse through a linked image root", async (t) => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "cd-image-link-"));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const target = path.join(root, "target");
  const linked = path.join(root, "linked");
  await fs.mkdir(target);
  await fs.symlink(target, linked, "junction");
  assert.throws(() => clearTemporaryImageFolder(linked), /real directory/);
});
