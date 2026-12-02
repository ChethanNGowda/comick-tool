// SPDX-License-Identifier: GPL-3.0-only

"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertCircle, Check, Database, FileJson, Save, ShieldCheck } from "lucide-react";
import { Button } from "@/components/atoms/Button";
import { Skeleton } from "@/components/atoms/Skeleton";
import { Thumbnail } from "@/components/atoms/Thumbnail";
import { TextArea } from "@/components/atoms/TextInput";
import { useToast } from "@/components/organisms/Toaster";
import { useToolFile } from "@/features/files/useToolFile";
import { plural } from "@/lib/format";
import type { StepStatus } from "@/types/steps";
import { parseImdbInput } from "../parse";
import type { ViewProps } from "./types";
import styles from "./ImdbInput.module.css";

export function ImdbInput({ toolId, file, refreshKey, onStatus }: ViewProps) {
  const { data, loading, error, save, revalidate } = useToolFile(toolId, file.path);
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const content = draft ?? data?.content ?? "";
  const parsed = useMemo(() => parseImdbInput(content), [content]);
  const toast = useToast();
  const changed = draft !== null && draft !== (data?.content ?? "");

  useEffect(() => {
    if (refreshKey) void revalidate();
  }, [refreshKey, revalidate]);

  useEffect(() => {
    let status: StepStatus;
    if (loading) status = { state: "pending", text: "Loading", ready: false };
    else if (parsed.state === "empty") status = { state: "pending", text: "Waiting for an IMDb JSON response", ready: false };
    else if (parsed.state === "invalid") status = { state: "error", text: "IMDb response needs attention", ready: false };
    else if (!data?.exists || changed) status = { state: "pending", text: "Valid response - save sanitized input", ready: false };
    else {
      const { summary } = parsed;
      const season = summary.seasons.length ? `season ${summary.seasons.join(", ")}` : "season unknown";
      status = { state: "done", text: `${summary.series}, ${season}, ${plural(summary.count, "episode")}`, ready: true };
    }
    onStatus({ ...status, modifiedAt: data?.modifiedAt ?? null });
  }, [loading, parsed, data?.exists, data?.modifiedAt, changed, onStatus]);

  async function persist() {
    if (parsed.state !== "ok" || saving) return;
    setSaving(true);
    try {
      await save(parsed.sanitized);
      setDraft(null);
      toast({ tone: "success", message: "Sanitized IMDb episode data saved locally" });
    } catch (e) {
      toast({ tone: "error", message: `Couldn't save the IMDb response: ${(e as Error).message}` });
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <div className={styles.loading} aria-label="Loading the IMDb response"><Skeleton height="2rem" /><Skeleton width="62%" height="1rem" /></div>;
  }

  return (
    <div className={styles.body}>
      <section className={styles.privacy}>
        <span className={styles.privacyIcon}><ShieldCheck size={17} aria-hidden /></span>
        <div>
          <strong>Local JSON import - no IMDb connection</strong>
          <p>The importer keeps only series and episode fields. Request context, headers, cookies and unrelated page data are discarded before saving. IMDb image links are reference previews; add an image you own or are authorized to upload for every episode.</p>
        </div>
      </section>

      <label className={styles.inputLabel} htmlFor="imdb-response-json">
        <span><FileJson size={15} aria-hidden /> IMDb pageProps JSON</span>
        <span className={styles.inputHint}>Paste the response you supplied</span>
      </label>
      <TextArea
        id="imdb-response-json"
        className={styles.textarea}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        placeholder={'Paste JSON containing pageProps.contentData.section.episodes.items\n\nThe input is sanitized when you save it.'}
        value={content}
        aria-invalid={parsed.state === "invalid"}
        onChange={(event) => setDraft(event.target.value)}
      />

      {error && <p className={styles.problem} role="alert"><AlertCircle size={15} aria-hidden /> {error.message}</p>}
      {parsed.state === "invalid" && <p className={styles.problem} role="alert"><AlertCircle size={15} aria-hidden /> {parsed.message}</p>}

      {parsed.state === "ok" && (
        <>
          <div className={styles.summary}>
            {parsed.summary.seriesImage ? (
              <Thumbnail src={parsed.summary.seriesImage} alt={`${parsed.summary.series} poster`} loading="lazy" className={styles.cover} />
            ) : (
              <div className={styles.coverMissing}><FileJson size={18} aria-hidden /></div>
            )}
            <div className={styles.series}>
              <span className={styles.kicker}>SERIES</span>
              <strong>{parsed.summary.series}</strong>
              <span className={styles.seriesId}>{parsed.summary.seriesId}</span>
            </div>
            <div className={styles.metrics}>
              <div><strong>{parsed.summary.count}</strong><span>episodes</span></div>
              <div><strong>{parsed.summary.seasons.join(", ") || "-"}</strong><span>seasons found</span></div>
              <div><strong>{parsed.summary.first} - {parsed.summary.last}</strong><span>response range</span></div>
              <div><strong>{parsed.summary.previewCount}/{parsed.summary.count}</strong><span>IMDb reference images</span></div>
              <div><strong>{parsed.summary.seriesRuntimeEstimate || "-"}</strong><span>series runtime</span></div>
            </div>
          </div>

          <div className={styles.completeness} aria-label="Metadata completeness">
            <Database size={15} aria-hidden />
            <span>{parsed.summary.missingRuntime ? `${parsed.summary.missingRuntime} missing episode runtimes` : "Episode runtimes found"}</span>
            {parsed.summary.estimatedRuntimeCount > 0 && <span>{parsed.summary.estimatedRuntimeCount} use {parsed.summary.seriesRuntimeEstimate} estimate</span>}
            <span>{parsed.summary.missingDate ? `${parsed.summary.missingDate} missing air dates` : "Air dates found"}</span>
            <span>{parsed.summary.missingDescription ? `${parsed.summary.missingDescription} missing descriptions` : "Descriptions found"}</span>
          </div>
          <p className={styles.caveat}>
            {parsed.summary.missingRuntime
              ? parsed.summary.seriesRuntimeEstimate
                ? `IMDb gives a series runtime of ${parsed.summary.seriesRuntimeEstimate}. The formatter will use that as a clearly labeled estimate for ${parsed.summary.estimatedRuntimeCount} episode(s) without an individual runtime. Verify each estimate before upload.`
                : `${parsed.summary.missingRuntime} episode(s) have no source runtime. The formatter leaves those values blank; fill in verified runtimes in the review step.`
              : "Runtime values are present in this response."}{" "}
            Check that IMDb titleText is appropriate as an English title before upload.
          </p>
        </>
      )}

      <footer className={styles.footer}>
        {data?.exists && !changed && !saving && <span className={styles.saved}><Check size={14} aria-hidden /> Sanitized response saved locally</span>}
        {changed && <span className={styles.unsaved}>Unsaved input</span>}
        <Button variant="primary" disabled={parsed.state !== "ok" || (!changed && !!data?.exists)} loading={saving} onClick={() => void persist()}>
          {!saving && <Save size={14} aria-hidden />}
          Save sanitized response
        </Button>
      </footer>
    </div>
  );
}
