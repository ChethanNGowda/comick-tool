// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

import fs from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { rejectRemote } from "@/lib/server/guard";
import { resolveToolImage } from "@/lib/server/tools";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const MAX_BYTES = 20 * 1024 * 1024;
const MIME_EXTENSIONS: Record<string, string[]> = {
  "image/png": [".png"],
  "image/jpeg": [".jpg", ".jpeg"],
  "image/webp": [".webp"],
  "image/gif": [".gif"],
  "image/avif": [".avif"],
};

function matchesImage(bytes: Uint8Array, type: string) {
  const starts = (...values: number[]) => values.every((value, index) => bytes[index] === value);
  const text = (start: number, end: number) => new TextDecoder().decode(bytes.slice(start, end));

  if (type === "image/png") return starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a);
  if (type === "image/jpeg") return starts(0xff, 0xd8, 0xff);
  if (type === "image/gif") return /^GIF8[79]a$/.test(text(0, 6));
  if (type === "image/webp") return text(0, 4) === "RIFF" && text(8, 12) === "WEBP";
  if (type === "image/avif") return text(4, 8) === "ftyp" && /avif|avis/.test(text(8, 16));
  return false;
}

/** Serve a validated local preview saved by an importer; no image fetching or writes occur here. */
export async function GET(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const url = new URL(req.url);
  const image = resolveToolImage(url.searchParams.get("tool") || "", url.searchParams.get("path") || "");
  if (!image) return NextResponse.json({ error: "Not an image this tool keeps" }, { status: 404 });

  let stat;
  try {
    stat = await fs.stat(image.full);
  } catch {
    return NextResponse.json({ error: "Image not found" }, { status: 404 });
  }
  if (!stat.isFile() || stat.size < 1 || stat.size > MAX_BYTES) {
    return NextResponse.json({ error: "Image not found" }, { status: 404 });
  }

  const etag = `"${stat.size.toString(36)}-${Math.floor(stat.mtimeMs).toString(36)}"`;
  const headers = {
    "Content-Type": image.type,
    "Cache-Control": "private, no-cache",
    ETag: etag,
    "X-Content-Type-Options": "nosniff",
  };
  if (req.headers.get("if-none-match") === etag) return new NextResponse(null, { status: 304, headers });
  return new NextResponse(new Uint8Array(await fs.readFile(image.full)), { headers });
}

/** Save a user-selected local preview image for an episode. */
export async function POST(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const form = await req.formData().catch(() => null);
  if (!form) {
    return NextResponse.json({ error: "Invalid form data" }, { status: 400 });
  }

  const tool = String(form.get("tool") ?? "");
  const rel = String(form.get("path") ?? "");
  const replace = form.get("replace") === "true";
  const file = form.get("file");
  const episodeImage = /^data\/images\/episode-[1-9]\d*\.(?:png|jpe?g|webp|gif|avif)$/i.test(rel);
  const characterTool =
    tool === "public/character-importer" ||
    tool === "public/animeplanet-character-importer" ||
    tool === "public/fandom-character-importer";
  const characterImage = characterTool && /^data\/images\/char-[1-9]\d*\.(?:png|jpe?g|webp|gif|avif)$/i.test(rel);

  if (!episodeImage && !characterImage) {
    return NextResponse.json({ error: "Invalid preview image destination" }, { status: 400 });
  }

  if (!(file instanceof File)) {
    return NextResponse.json({ error: "Choose a local image file" }, { status: 400 });
  }

  if (file.size < 1 || file.size > MAX_BYTES) {
    return NextResponse.json({ error: "Image must be between 1 byte and 20 MB" }, { status: 413 });
  }

  const type = file.type.toLowerCase();
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (!MIME_EXTENSIONS[type] || !matchesImage(bytes, type)) {
    return NextResponse.json({ error: "The selected file is not a supported valid image" }, { status: 400 });
  }

  const image = resolveToolImage(tool, rel);
  if (!image || image.type !== type) {
    return NextResponse.json({ error: "Image format does not match the destination extension" }, { status: 400 });
  }

  await fs.mkdir(path.dirname(image.full), { recursive: true });
  try {
    await fs.writeFile(image.full, bytes, { flag: replace ? "w" : "wx" });
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "EEXIST") {
      return NextResponse.json(
        { error: "An image already exists for this episode; confirm replacement first" },
        { status: 409 },
      );
    }
    throw error;
  }

  return NextResponse.json({
    ok: true,
    path: rel,
    source: "upload",
    bytes: bytes.length,
    type,
  });
}
