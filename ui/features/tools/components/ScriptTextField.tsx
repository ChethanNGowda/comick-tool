// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useEffect, useRef, useState } from "react";
import { CornerDownRight } from "lucide-react";
import { TextArea, TextInput } from "@/components/atoms/TextInput";
import { Field } from "@/components/molecules/Field";
import { cn } from "@/lib/cn";
import { slugFrom } from "@/lib/slug";
import type { Field as ScriptField } from "@/types/tools";
import styles from "./ScriptTextField.module.css";

type TextField = Extract<ScriptField, { type: "text" }>;

type SearchResult = {
  hid: string;
  slug: string;
  title: string;
  year: number | null;
  country: string | null;
  media_type: string;
};

/**
 * How long the value is once the script has added its own text after it.
 * The scripts end the typed part with a full stop when it has none, so the
 * credit reads as its own sentence, and that counts too.
 */
export function sentLength(field: TextField, value: string): number {
  const own = value.trim();
  if (!field.appended) return own.length;
  if (!own) return field.appended.length;
  const stop = /[.!?]$/.test(own) ? 0 : 1;
  return own.length + stop + 1 + field.appended.length;
}

export function overLimit(field: TextField, value: string): boolean {
  return field.maxLength !== undefined && sentLength(field, value) > field.maxLength;
}

type Props = {
  field: TextField;
  value: string;
  onChange: (value: string) => void;
};

export function ScriptTextField({ field, value, onChange }: Props) {
  const length = sentLength(field, value);
  const over = overLimit(field, value);
  const canSearch = Boolean(field.slugFrom?.includes("comic")) && !field.multiline;

  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<SearchResult[]>([]);
  const [searchError, setSearchError] = useState<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const skipNextSearch = useRef(false);

  const change = (text: string) => {
    const next = field.slugFrom ? slugFrom(text, field.slugFrom) : text;
    if (next !== text) skipNextSearch.current = true;
    onChange(next);
  };

  useEffect(() => {
    if (!canSearch) return;
    const handleOutside = (event: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, [canSearch]);

  useEffect(() => {
    if (!canSearch) return;
    if (skipNextSearch.current) {
      skipNextSearch.current = false;
      return;
    }
    const q = value.trim();
    if (q.length < 2 || q.includes("/") || !open) {
      setResults([]);
      setSearchError(null);
      setSearching(false);
      return;
    }

    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setSearching(true);
      setSearchError(null);
      try {
        const res = await fetch(`/api/comick/search?q=${encodeURIComponent(q)}`, { signal: controller.signal });
        const body = (await res.json().catch(() => ({}))) as { results?: SearchResult[]; error?: string };
        if (!res.ok) throw new Error(body.error || "Search failed");
        setResults(body.results ?? []);
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setSearchError((err as Error).message || "Could not search ComicK");
          setResults([]);
        }
      } finally {
        setSearching(false);
      }
    }, 250);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [canSearch, open, value]);

  const counter = field.maxLength ? (
    <span className={cn(over && styles.over)}>
      {length.toLocaleString("en-US")} / {field.maxLength.toLocaleString("en-US")}
    </span>
  ) : undefined;
  const error = over ? `${(length - field.maxLength!).toLocaleString("en-US")} characters too long, counting the credit added at the end` : undefined;

  const inputElement = (id: string, note: string | undefined) =>
    field.prefix ? (
      <div className={styles.group}>
        <span className={styles.prefix} aria-hidden>
          {field.prefix}
        </span>
        <TextInput
          id={id}
          placeholder={field.placeholder}
          value={value}
          aria-describedby={note}
          className={styles.groupInput}
          onFocus={() => canSearch && setOpen(true)}
          onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
          onChange={(e) => {
            if (canSearch) setOpen(true);
            change(e.target.value);
          }}
        />
      </div>
    ) : (
      <TextInput
        id={id}
        placeholder={field.placeholder}
        value={value}
        aria-describedby={note}
        onFocus={() => canSearch && setOpen(true)}
        onKeyDown={(e) => { if (e.key === "Escape") setOpen(false); }}
        onChange={(e) => {
          if (canSearch) setOpen(true);
          change(e.target.value);
        }}
      />
    );

  return (
    <Field label={field.label} hint={field.hint} error={error} aside={counter} className={cn((field.multiline || field.prefix) && styles.wide, field.prefix && styles.prefixed)}>
      {(id, note) =>
        field.multiline ? (
          <div className={cn(styles.composer, over && styles.composerOver)}>
            <TextArea
              id={id}
              rows={3}
              placeholder={field.placeholder}
              value={value}
              aria-invalid={over}
              aria-describedby={note}
              className={styles.area}
              onChange={(e) => change(e.target.value)}
            />
            {field.appended && (
              <div className={styles.appended}>
                <CornerDownRight size={13} aria-hidden className={styles.appendedIcon} />
                <span>
                  <span className={styles.appendedLabel}>Added at the end</span>
                  {field.appended}
                </span>
              </div>
            )}
          </div>
        ) : canSearch ? (
          <div ref={wrapRef} className={styles.searchWrap}>
            {inputElement(id, note)}
            {open && value.trim().length >= 2 && !value.includes("/") && (
              <div className={styles.searchDropdown} role="listbox" aria-label="ComicK search results">
                {searching && <div className={styles.searchState}>Searching ComicK…</div>}
                {!searching && searchError && <div className={styles.searchState}>{searchError}</div>}
                {!searching && !searchError && results.length === 0 && (
                  <div className={styles.searchState}>No matching titles found. You can still type or paste a slug.</div>
                )}
                {!searching && !searchError && results.map((item) => (
                  <button
                    key={item.hid}
                    type="button"
                    role="option"
                    aria-selected={value === item.slug}
                    className={styles.searchOption}
                    onClick={() => {
                      skipNextSearch.current = true;
                      onChange(item.slug);
                      setOpen(false);
                    }}
                  >
                    <span className={styles.searchTitleRow}>
                      <span className={styles.searchTitle}>{item.title}</span>
                      {item.media_type && <span className={styles.searchBadge}>{item.media_type}</span>}
                    </span>
                    <span className={styles.searchMeta}>
                      {[item.slug, item.year, item.country].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        ) : (
          inputElement(id, note)
        )
      }
    </Field>
  );
}
