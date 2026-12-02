
// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

import fs from "node:fs/promises";
import path from "node:path";
import { NextResponse } from "next/server";
import { rejectRemote } from "@/lib/server/guard";
import { resolveToolFile, resolveToolImage } from "@/lib/server/tools";
import { readEnv } from "@/lib/server/env";
import { downloadAndRecordEpisodeImage } from "@/lib/server/imdbImages.mjs";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const imdbDownloads = new Set<string>();

const MAX_BYTES = 20 * 1024 * 1024;
const MIME_EXTENSIONS: Record<string, string[]> = {
  "image/png": [".png"],
  "image/jpeg": [".jpg", ".jpeg"],
  "image/webp": [".webp"],
  "image/gif": [".gif"],
  "image/avif": [".avif"],
};

function matchesImage(bytes: Uint8Array, type: string) {
  const starts = (...values: number[]) =>
    values.every((value, index) => bytes[index] === value);

  const text = (start: number, end: number) =>
    new TextDecoder().decode(bytes.slice(start, end));

  if (type === "image/png")
    return starts(0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a);

  if (type === "image/jpeg")
    return starts(0xff, 0xd8, 0xff);

  if (type === "image/gif")
    return /^GIF8[79]a$/.test(text(0, 6));

  if (type === "image/webp")
    return text(0, 4) === "RIFF" && text(8, 12) === "WEBP";

  if (type === "image/avif")
    return text(4, 8) === "ftyp" && /avif|avis/.test(text(8, 16));

  return false;
}

export async function GET(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const url = new URL(req.url);

  if (url.searchParams.get("mode") === "imdb-image-status") {
    return NextResponse.json({
      enabled: (readEnv().COMICK_TOOLS_IMDB_IMAGES_LICENSED ?? "").trim().toLowerCase() === "true",
    });
  }

  const image = resolveToolImage(
    url.searchParams.get("tool") || "",
    url.searchParams.get("path") || "",
  );

  if (!image) {
    return NextResponse.json(
      { error: "Not an image this tool keeps" },
      { status: 404 },
    );
  }

  let stat;

  try {
    stat = await fs.stat(image.full);
  } catch {
    return NextResponse.json(
      { error: "Image not found" },
      { status: 404 },
    );
  }

  if (!stat.isFile() || stat.size > MAX_BYTES) {
    return NextResponse.json(
      { error: "Image not found" },
      { status: 404 },
    );
  }

  const etag = `"${stat.size.toString(36)}-${Math.floor(stat.mtimeMs).toString(36)}"`;

  const headers = {
    "Content-Type": image.type,
    "Cache-Control": "private, no-cache",
    ETag: etag,
    "X-Content-Type-Options": "nosniff",
  };

  if (req.headers.get("if-none-match") === etag) {
    return new NextResponse(null, { status: 304, headers });
  }

  return new NextResponse(
    new Uint8Array(await fs.readFile(image.full)),
    { headers },
  );
}

/** Save an uploaded image or download an IMDb preview for one episode. */
export async function POST(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  if (req.headers.get("content-type")?.toLowerCase().includes("application/json")) {
    const body = await req.json().catch(() => null) as { action?: string; episodeId?: string } | null;
    if (body?.action !== "download-imdb" || typeof body.episodeId !== "string" || !/^tt\d+$/.test(body.episodeId)) {
      return NextResponse.json({ error: "Provide a valid IMDb episode ID" }, { status: 400 });
    }
    if ((readEnv().COMICK_TOOLS_IMDB_IMAGES_LICENSED ?? "").trim().toLowerCase() !== "true") {
      return NextResponse.json({ error: "IMDb image downloads are disabled. Enable them only when your license permits downloading and ComicK upload." }, { status: 403 });
    }
    const episodeId = body.episodeId;
    if (imdbDownloads.has(episodeId)) return NextResponse.json({ error: "This episode image is already being processed" }, { status: 409 });
    const outputPath = resolveToolFile("public/imdb-importer", "data/output.txt");
    if (!outputPath) return NextResponse.json({ error: "IMDb import output file is unavailable" }, { status: 404 });
    imdbDownloads.add(episodeId);
    try {
      const probe = resolveToolImage("public/imdb-importer", "data/images/.probe.png");
      if (!probe) throw new Error("IMDb image storage directory is unavailable");
      const imagesDir = path.dirname(probe.full);
      const result = await downloadAndRecordEpisodeImage({ outputFile: outputPath, imagesDir, episodeId });
      const image = resolveToolImage("public/imdb-importer", `data/${result.path}`);
      if (!image || image.type !== result.type) throw new Error("Could not resolve a safe local image destination");
      return NextResponse.json({ ok: true, episodeId, ...result });
    } catch (error) {
      const code = typeof (error as { code?: unknown })?.code === "string" ? (error as { code: string }).code : "download_failed";
      const message = error instanceof Error ? error.message : "IMDb image download failed";
      return NextResponse.json({ error: message, code }, { status: code === "missing_url" ? 422 : 502 });
    } finally {
      imdbDownloads.delete(episodeId);
    }
  }

  const form = await req.formData().catch(() => null);

  if (!form) {
    return NextResponse.json(
      { error: "Invalid form data" },
      { status: 400 },
    );
  }

  const tool = String(form.get("tool") ?? "");
  const rel = String(form.get("path") ?? "");
  const replace = form.get("replace") === "true";
  const file = form.get("file");

  if (
    tool !== "public/imdb-importer" ||
    !/^data\/images\/episode-[1-9]\d*\.(?:png|jpe?g|webp|gif|avif)$/i.test(rel)
  ) {
    return NextResponse.json(
      { error: "Invalid IMDb episode image destination" },
      { status: 400 },
    );
  }

  if (!(file instanceof File)) {
    return NextResponse.json(
      { error: "Choose a local image file" },
      { status: 400 },
    );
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
    return NextResponse.json(
      { error: "Image format does not match the destination extension" },
      { status: 400 },
    );
  }

  await fs.mkdir(path.dirname(image.full), { recursive: true });

  try {
    await fs.writeFile(image.full, bytes, {
      flag: replace ? "w" : "wx",
    });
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
