// SPDX-License-Identifier: GPL-3.0-only

import { NextResponse } from "next/server";
import { rejectRemote } from "@/lib/server/guard";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const SEARCH_URL = "https://api.comick.dev/v1.0/search/";
const MAX_RESULTS = 20;

type CatalogTitle = {
  id?: number;
  hid?: string;
  slug?: string;
  title?: string;
  md_titles?: Array<{ title?: string }>;
  year?: number | null;
  country?: string | null;
  media_type?: string;
};

type VerifiedCatalogTitle = CatalogTitle & { hid: string; slug: string; title: string };

function isCatalogTitle(value: unknown): value is VerifiedCatalogTitle {
  if (!value || typeof value !== "object") return false;
  const title = value as CatalogTitle;
  return typeof title.hid === "string"
    && /^[A-Za-z0-9_-]{1,64}$/.test(title.hid)
    && typeof title.slug === "string"
    && /^[A-Za-z0-9._~-]{1,200}$/.test(title.slug)
    && typeof title.title === "string";
}

export async function GET(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;

  const query = new URL(req.url).searchParams.get("q")?.trim() ?? "";
  if (query.length < 2 || query.length > 100) {
    return NextResponse.json({ error: "Search text must be between 2 and 100 characters" }, { status: 400 });
  }

  const url = new URL(SEARCH_URL);
  url.searchParams.set("q", query);
  url.searchParams.set("page", "1");
  url.searchParams.set("limit", String(MAX_RESULTS));

  try {
    const response = await fetch(url, {
      headers: { Accept: "application/json" },
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(10_000),
    });
    if (!response.ok) {
      return NextResponse.json({ error: `ComicK search failed (HTTP ${response.status})` }, { status: 502 });
    }

    const payload: unknown = await response.json();
    if (!Array.isArray(payload)) {
      return NextResponse.json({ error: "ComicK returned an unexpected search response" }, { status: 502 });
    }
    const titles = payload.filter(isCatalogTitle);
    if (titles.length !== payload.length) {
      return NextResponse.json({ error: "ComicK returned incomplete title records" }, { status: 502 });
    }

    const results = titles.slice(0, MAX_RESULTS).map((title) => ({
      id: title.id ?? null,
      hid: title.hid,
      slug: title.slug,
      title: title.title,
      alternate_titles: (title.md_titles ?? [])
        .map((item) => item?.title)
        .filter((item): item is string => typeof item === "string")
        .slice(0, 12),
      year: typeof title.year === "number" ? title.year : null,
      country: typeof title.country === "string" ? title.country : null,
      media_type: typeof title.media_type === "string" ? title.media_type : "",
      url: `https://comick.dev/comic/${encodeURIComponent(title.slug)}`,
    }));

    return NextResponse.json({ results });
  } catch {
    return NextResponse.json({ error: "Could not reach ComicK search. Check the connection and retry." }, { status: 502 });
  }
}
