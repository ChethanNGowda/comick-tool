// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useEffect, useState } from "react";
import { BookOpen, Clapperboard, Eye, Trash2, UserRound } from "lucide-react";
import { Button } from "@/components/atoms/Button";
import { Select } from "@/components/atoms/TextInput";
import { Field } from "@/components/molecules/Field";
import { OptionCards } from "@/components/molecules/OptionCards";
import { StepCard } from "@/components/molecules/StepCard";
import { SwitchField } from "@/components/molecules/SwitchField";
import { overLimit, ScriptTextField } from "@/features/tools/components/ScriptTextField";
import { useScriptRun } from "@/features/tools/useScriptRun";
import { comickLink } from "@/lib/slug";
import type { StepState } from "@/types/steps";
import type { Field as ToolField, FieldValues } from "@/types/tools";
import type { FlowProps } from "../types";
import { describe, kindOf, sourceReady, userIdIn, valuesToSend, type Source } from "./plan";
import styles from "./MassDeleteFlow.module.css";

type TextField = Extract<ToolField, { type: "text" }>;

const sources = [
  { value: "comic", title: "A comic", description: "Its chapters, narrowed by language, group and number.", icon: BookOpen },
  { value: "anime", title: "An anime", description: "Its episodes, narrowed by number.", icon: Clapperboard },
  { value: "user", title: "One user's uploads", description: "Every chapter they uploaded, narrowed from there.", icon: UserRound },
] as const;

const chapterLanguages = [
  ["en", "English"], ["ja", "Japanese"], ["ko", "Korean"], ["zh", "Chinese"], ["zh-hk", "Chinese (Traditional)"],
  ["vi", "Vietnamese"], ["id", "Indonesian"], ["th", "Thai"], ["fr", "French"], ["es-la", "Spanish (Latin America)"],
  ["es-es", "Spanish (Spain)"], ["pt-br", "Portuguese (Brazil)"], ["de", "German"], ["it", "Italian"], ["ru", "Russian"],
  ["ar", "Arabic"], ["tr", "Turkish"], ["pl", "Polish"], ["ms", "Malay"],
] as const;

// Each card's input reads like the page it points at, the same way the
// importer shows comick.dev/anime/ in front of its slug.
const inputs: Record<Source, { flag: string; label: string; prefix: string; placeholder: string; hint: string }> = {
  comic: {
    flag: "--slug",
    label: "Comic",
    prefix: "comick.dev/comic/",
    placeholder: "solo-leveling",
    hint: "Paste the comic's link or type its slug.",
  },
  anime: {
    flag: "--slug",
    label: "Anime",
    prefix: "comick.dev/anime/",
    placeholder: "tensei-shitara-slime-datta-ken",
    hint: "Paste the anime's link or type its slug.",
  },
  user: {
    flag: "--user",
    label: "User",
    prefix: "comick.dev/user/",
    placeholder: "dd7d7c2f-b819-4461-93a2-fba1fd2323d2",
    hint: "Paste their profile link or type the user id.",
  },
};

/**
 * The mass deleter as four steps: which list, what in it, why, then go.
 * Fields come from the manifest so labels and hints live in one place, and
 * the run goes through the same server path as any other script.
 */
export function MassDeleteFlow({ tool, busy, onStarted }: FlowProps) {
  const script = tool.scripts[0];
  const [source, setSource] = useState<Source>("comic");
  const [groups, setGroups] = useState<string[]>([]);
  const [groupStatus, setGroupStatus] = useState<"idle" | "loading" | "loaded" | "error">("idle");
  // Deletion opens in preview mode. Turning this off is an explicit second
  // decision, and the backend still requires the typed DELETE confirmation.
  const [values, setValues] = useState<FieldValues>({ "--dry-run": true });
  const { starting, error, start } = useScriptRun(tool.id, script, onStarted);

  const set = (flag: string, value: string | boolean) => setValues((v) => ({ ...v, [flag]: value }));
  const text = (flag: string) => String(values[flag] ?? "");
  const field = (flag: string) => {
    const found = script.fields.find((f) => f.flag === flag);
    return found?.type === "text" ? found : null;
  };
  const input = (flag: string) => {
    const f = field(flag);
    return f ? <ScriptTextField key={flag} field={f} value={text(flag)} onChange={(v) => set(flag, v)} /> : null;
  };

  const kind = kindOf(source);
  const ready = sourceReady(source, values);
  const slug = text("--slug").trim();
  const language = text("--lang") || "en";

  useEffect(() => {
    if (source !== "comic" || !slug) {
      setGroups([]);
      setGroupStatus("idle");
      return;
    }
    const controller = new AbortController();
    setGroups([]);
    set("--group", "");
    setGroupStatus("loading");
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch("/api/mass-delete/groups", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ slug, language }),
          signal: controller.signal,
        });
        const data = await response.json() as { groups?: string[] };
        if (!response.ok || !Array.isArray(data.groups)) throw new Error("Group lookup failed");
        setGroups(data.groups);
        setGroupStatus("loaded");
        if (data.groups.length === 1) set("--group", data.groups[0]);
      } catch {
        if (!controller.signal.aborted) setGroupStatus("error");
      }
    }, 450);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
    // set() only wraps React's stable state setter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source, slug, language]);

  // The step one input, styled per card. A pasted link is cut down to what
  // the script needs, and a comic link pasted on the anime card (or the
  // other way round) moves to the card it belongs to.
  const where = inputs[source];
  const base = field(where.flag);
  const whereField: TextField | null = base && { ...base, label: where.label, prefix: where.prefix, placeholder: where.placeholder, hint: where.hint, slugFrom: undefined };
  function changeWhere(raw: string) {
    if (source === "user") {
      const id = raw.includes("/") ? userIdIn(raw) : null;
      set("--user", id ?? raw);
      return;
    }
    const link = comickLink(raw, ["comic", "anime"]);
    if (link) {
      setSource(link.section === "anime" ? "anime" : "comic");
      set("--slug", link.slug);
    } else set("--slug", raw);
    set("--group", "");
  }
  const dryRun = values["--dry-run"] === true;
  // Keep the visible English default, submitted argument and preview summary
  // aligned. User-upload lists intentionally retain their all-language default.
  const effectiveValues: FieldValues = source === "comic" && !text("--lang")
    ? { ...values, "--lang": "en" }
    : values;
  const reasonField = field("--reason");
  const reasonTooLong = !!reasonField && overLimit(reasonField, text("--reason"));

  // Step one names the list once it's clear, and calls out a link with no
  // user id in it rather than just waiting.
  const sourceStatus: { state: StepState; text: string } = ready
    ? { state: "done", text: source === "user" ? `User ${userIdIn(text("--user"))!.slice(0, 8)}` : text("--slug").trim() }
    : source === "user" && text("--user").trim()
      ? { state: "error", text: "No user id in that" }
      : { state: "pending", text: `Name the ${source === "user" ? "user" : source}` };

  const waiting = <p className={styles.waiting}>Finish step 1 first.</p>;
  const select = text("--select").trim();

  return (
    <ol className={styles.flow}>
      <StepCard index={1} title="Where to delete from" state={sourceStatus.state} status={sourceStatus.text}>
        <div className={styles.body}>
          <OptionCards label="Delete from" options={sources} value={source} onChange={(next) => { setSource(next); set("--group", ""); }} />
          {whereField && <ScriptTextField field={whereField} value={text(where.flag)} onChange={changeWhere} />}
        </div>
      </StepCard>

      <StepCard
        index={2}
        title="What to delete"
        state={!ready ? "blocked" : select ? "done" : "pending"}
        status={!ready ? "Waiting for step 1" : select ? `${kind === "episode" ? "Episodes" : "Chapters"} ${select}` : "Numbers get asked in the console"}
      >
        {!ready ? (
          waiting
        ) : (
          <div className={styles.body}>
            {source === "comic" && (
              <p className={styles.note}>
                Pick a language first. The group list is loaded from ComicK for this comic and language.
              </p>
            )}
            {source === "user" && <p className={styles.note}>The uploads list only has chapters, so that's what gets deleted.</p>}
            <div className={styles.grid}>
              {source !== "anime" && (
                <Field label="Chapter language" hint="Choose one language or include every language.">
                  {(id, describedBy) => (
                      <Select id={id} value={text("--lang") || "en"} aria-describedby={describedBy} onChange={(event) => { set("--lang", event.target.value); set("--group", ""); }}>
                      {chapterLanguages.map(([code, name]) => <option key={code} value={code}>{name} ({code})</option>)}
                      <option value="all">All languages</option>
                    </Select>
                  )}
                </Field>
              )}
              {source === "comic" && (
                <div className={styles.groupFilter}>
                  <Field label="Scanlation group" hint="Choose one of the groups ComicK returned. This keeps the deletion scope specific.">
                    {(id, describedBy) => (
                      <Select
                        id={id}
                        value={text("--group")}
                        aria-describedby={describedBy}
                        disabled={groupStatus !== "loaded" || groups.length === 0}
                        onChange={(event) => set("--group", event.target.value)}
                      >
                        <option value="">{groupStatus === "loading" ? "Loading groups…" : groupStatus === "error" ? "Groups unavailable" : groups.length ? "Choose a group" : "No groups found"}</option>
                        {groups.map((group) => <option key={group} value={group}>{group}</option>)}
                      </Select>
                    )}
                  </Field>
                  <p className={styles.groupStatus} aria-live="polite">
                    {groupStatus === "loading" && "Loading groups from ComicK…"}
                    {groupStatus === "error" && "Could not load groups. Check your ComicK connection, then edit the comic slug or language to try again."}
                    {groupStatus === "loaded" && groups.length === 0 && "ComicK returned no chapters or scanlation groups for this language."}
                    {groupStatus === "loaded" && groups.length > 0 && `${groups.length} ${groups.length === 1 ? "group" : "groups"} found${text("--group") ? ` · ${text("--group")} selected` : ""}.`}
                  </p>
                </div>
              )}
              {source === "user" && input("--comic")}
              {input("--select")}
            </div>
          </div>
        )}
      </StepCard>

      <StepCard
        index={3}
        title="Why"
        state={!ready ? "blocked" : reasonTooLong ? "error" : text("--reason").trim() ? "done" : "pending"}
        status={!ready ? "Waiting for step 1" : reasonTooLong ? "Too long" : text("--reason").trim() ? "Reason given" : "Asked in the console if left blank"}
      >
        {!ready ? waiting : <div className={styles.body}>{input("--reason")}</div>}
      </StepCard>

      <StepCard index={4} title={dryRun ? "Preview deletion" : "Delete"} state={ready ? "pending" : "blocked"} status={ready ? (dryRun ? "Preview only · no records removed" : "Ready when you are") : "Waiting for step 1"}>
        {!ready ? (
          waiting
        ) : (
          <div className={styles.body}>
            <div className={styles.summary} data-dry={dryRun}>
              {dryRun ? <Eye size={18} aria-hidden /> : <Trash2 size={18} aria-hidden />}
              <p>{describe(source, effectiveValues)}</p>
            </div>
            <div className={styles.toggles}>
              <SwitchField
                label="Preview only, delete nothing"
                hint="Recommended first. Review the exact eligible records, then turn this off only when ready to delete."
                checked={dryRun}
                onChange={(on) => set("--dry-run", on)}
              />
            </div>
            <footer className={styles.footer}>
              <Button
                size="lg"
                variant={dryRun ? "primary" : "danger"}
                loading={starting}
                disabled={busy || reasonTooLong || (source === "comic" && (!text("--group") || groupStatus !== "loaded"))}
                onClick={() => !busy && !starting && void start(valuesToSend(source, effectiveValues))}
              >
                {!starting && (dryRun ? <Eye size={15} aria-hidden /> : <Trash2 size={15} aria-hidden />)}
                {starting ? "Starting" : dryRun ? "Run preview" : "Delete selected records"}
              </Button>
              {!starting && <span className={styles.footNote}>{dryRun ? "Preview mode sends no delete requests." : <>Deletion still requires typing <kbd>DELETE</kbd> in the run console.</>}</span>}
              {busy && !starting && <span className={styles.footNote}>Another run is going. Stop it or wait for it to finish.</span>}
              {error && (
                <span className={styles.error} role="alert">
                  {error}
                </span>
              )}
            </footer>
          </div>
        )}
      </StepCard>
    </ol>
  );
}
