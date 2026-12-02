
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
const ALLOWED_IMAGE_HOSTS = new Set([
  "m.media-amazon.com",
  "images-na.ssl-images-amazon.com",
]);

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

function validImageUrl(value: string): URL | null {
  try {
    const url = new URL(value);

    if (
      url.protocol !== "https:" ||
      !ALLOWED_IMAGE_HOSTS.has(url.hostname) ||
      url.username ||
      url.password ||
      (url.port && url.port !== "443")
    ) {
      return null;
    }

    return url;
  } catch {
    return null;
  }
}

async function readLimited(
  response: Response,
): Promise<Uint8Array | null> {
  const length = Number(response.headers.get("content-length") || 0);

  if (length > MAX_BYTES) return null;
  if (!response.body) return null;

  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      total += value.length;

      if (total > MAX_BYTES) {
        await reader.cancel();
        return null;
      }

      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }

  const result = new Uint8Array(total);
  let offset = 0;

  for (const chunk of chunks) {
    result.set(chunk, offset);
    offset += chunk.length;
  }

  return result;
}

async function downloadImage(
  rawUrl: string,
): Promise<{ bytes: Uint8Array; type: string } | null> {
  let url = validImageUrl(rawUrl);
  if (!url) return null;

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);

  try {
    let response: Response | null = null;

    // Follow only a small number of redirects, validating every destination.
    for (let attempt = 0; attempt < 4; attempt++) {
      response = await fetch(url, {
        method: "GET",
        redirect: "manual",
        signal: controller.signal,
        headers: {
          Accept: "image/avif,image/webp,image/png,image/jpeg,image/gif",
          "User-Agent": "Mozilla/5.0",
        },
      });

      if ([301, 302, 303, 307, 308].includes(response.status)) {
        const location = response.headers.get("location");
        await response.body?.cancel();

        if (!location || attempt === 3) return null;

        url = validImageUrl(new URL(location, url).toString());
        if (!url) return null;

        continue;
      }

      break;
    }

    if (!response?.ok) {
      await response?.body?.cancel();
      return null;
    }

    const type = (response.headers.get("content-type") || "")
      .split(";")[0]
      .trim()
      .toLowerCase();

    if (!MIME_EXTENSIONS[type]) {
      await response.body?.cancel();
      return null;
    }

    const bytes = await readLimited(response);

    if (!bytes || bytes.length === 0 || !matchesImage(bytes, type)) {
      return null;
    }

    return { bytes, type };
  } finally {
    clearTimeout(timeout);
  }
}

export async function GET(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const url = new URL(req.url);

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
  const imageUrl = String(form.get("imageUrl") ?? "");

  if (
    tool !== "public/imdb-importer" ||
    !/^data\/images\/episode-[1-9]\d*\.(?:png|jpe?g|webp|gif|avif)$/i.test(rel)
  ) {
    return NextResponse.json(
      { error: "Invalid IMDb episode image destination" },
      { status: 400 },
    );
  }

  let bytes: Uint8Array;
  let type: string;

  if (imageUrl) {
    // Download the preview directly from the approved IMDb image CDN.
    const downloaded = await downloadImage(imageUrl).catch(() => null);

    if (!downloaded) {
      return NextResponse.json(
        { error: "Could not download or validate the IMDb preview image" },
        { status: 502 },
      );
    }

    bytes = downloaded.bytes;
    type = downloaded.type;
  } else if (file instanceof File) {
    if (file.size < 1 || file.size > MAX_BYTES) {
      return NextResponse.json(
        { error: "Image must be between 1 byte and 20 MB" },
        { status: 413 },
      );
    }

    type = file.type.toLowerCase();
    bytes = new Uint8Array(await file.arrayBuffer());

    if (!MIME_EXTENSIONS[type] || !matchesImage(bytes, type)) {
      return NextResponse.json(
        { error: "The selected file is not a supported valid image" },
        { status: 400 },
      );
    }
  } else {
    return NextResponse.json(
      { error: "Provide an IMDb image URL or choose an image file" },
      { status: 400 },
    );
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
    source: imageUrl ? "imdb" : "upload",
    bytes: bytes.length,
    type,
  });
}
