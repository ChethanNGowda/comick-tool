// SPDX-License-Identifier: GPL-3.0-only

import { execFile as execFileCallback } from "node:child_process";
import { promisify } from "node:util";
import { NextResponse } from "next/server";
import { cookieConfigured } from "@/lib/server/tools";
import { termsAccepted } from "@/lib/server/env";
import { rejectRemote } from "@/lib/server/guard";
import { REPO_ROOT } from "@/lib/server/paths";
import { pythonCommand } from "@/lib/server/runs";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const execFile = promisify(execFileCallback);

export async function POST(req: Request) {
  const refused = rejectRemote(req);
  if (refused) return refused;
  if (!termsAccepted()) return NextResponse.json({ error: "Accept the ComicK terms before looking up groups" }, { status: 403 });
  if (!cookieConfigured()) return NextResponse.json({ error: "Configure the ComicK session before looking up groups" }, { status: 412 });

  let body: { slug?: unknown; language?: unknown };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Expected a JSON body" }, { status: 400 });
  }
  const slug = typeof body.slug === "string" ? body.slug.trim() : "";
  const language = typeof body.language === "string" ? body.language : "";
  if (!/^[A-Za-z0-9._~-]{1,200}$/.test(slug)) return NextResponse.json({ error: "Enter a valid ComicK comic slug" }, { status: 400 });
  if (language !== "all" && !/^[a-z]{2,3}(?:-[a-z]{2,3})?$/.test(language)) {
    return NextResponse.json({ error: "Choose a valid chapter language" }, { status: 400 });
  }

  try {
    const { stdout } = await execFile(
      pythonCommand,
      ["-u", "tools/admin/mass-deleter/list_groups.py", `--slug=${slug}`, `--lang=${language}`],
      { cwd: REPO_ROOT, windowsHide: true, timeout: 120_000, maxBuffer: 1024 * 1024, encoding: "utf8" },
    );
    const result = JSON.parse(stdout.trim()) as { ok?: boolean; groups?: unknown; error?: string };
    if (!result.ok || !Array.isArray(result.groups) || !result.groups.every((group) => typeof group === "string")) {
      return NextResponse.json({ error: result.error || "ComicK group lookup failed" }, { status: 502 });
    }
    return NextResponse.json({ groups: result.groups });
  } catch {
    // Do not expose subprocess output: provider responses can contain account or request details.
    return NextResponse.json({ error: "Could not load groups from ComicK. Check the connection and try again." }, { status: 502 });
  }
}
