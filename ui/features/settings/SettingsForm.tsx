// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

"use client";

import { useState } from "react";
import { CircleCheck, Eye, EyeOff, KeyRound, RotateCw, Trash2, TriangleAlert, Wifi } from "lucide-react";
import { Button } from "@/components/atoms/Button";
import { TextInput } from "@/components/atoms/TextInput";
import { Field } from "@/components/molecules/Field";
import { SwitchField } from "@/components/molecules/SwitchField";
import { HttpError, request } from "@/lib/http";
import { RestartOverlay } from "@/features/updates/components/RestartOverlay";
import { waitForRestart } from "@/features/updates/useVersion";
import type { Settings, SettingsUpdate } from "@/types/settings";
import { useSettings } from "./useSettings";
import styles from "./SettingsForm.module.css";

type Props = {
  settings: Settings;
  /** Called once a save has gone through. */
  onSaved?: () => void;
  /** Text on the save button, like "Save and continue" in the first-run dialog. */
  saveLabel?: string;
  /** Extra buttons next to save, like "Later". */
  extra?: React.ReactNode;
};

/** The .env settings people need, with the cookie handled carefully. */
export function SettingsForm({ settings, onSaved, saveLabel = "Save", extra }: Props) {
  const { save } = useSettings();
  // The cookie is never sent back from the server, so its box starts empty
  // and only a new value replaces the saved one.
  const [cookie, setCookie] = useState("");
  const [showCookie, setShowCookie] = useState(false);
  const [uploads, setUploads] = useState(settings.uploadsPerSecond);
  const [requests, setRequests] = useState(settings.requestsPerMinute);
  const [apiBase, setApiBase] = useState(settings.apiBase);
  const [network, setNetwork] = useState(settings.network.enabled);
  const [restarting, setRestarting] = useState(false);
  const [restartError, setRestartError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function submit(update: SettingsUpdate) {
    setBusy(true);
    setError(null);
    setProblems({});
    setSaved(false);
    try {
      await save(update);
      setCookie("");
      setSaved(true);
      onSaved?.();
    } catch (e) {
      if (e instanceof HttpError && e.body.problems) setProblems(e.body.problems as Record<string, string>);
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function saveAll(event: React.FormEvent) {
    event.preventDefault();
    const update: SettingsUpdate = { uploadsPerSecond: uploads, requestsPerMinute: requests, apiBase, network };
    if (cookie.trim()) update.cookie = cookie;
    void submit(update);
  }

  // The server picks where to listen when it starts, so a saved change
  // waits for a restart. Unknown (the dev server) never asks for one.
  const live = settings.network.listening;
  const needsRestart = live !== null && (settings.network.enabled ? live === "local" : live === "network");
  const reachable = settings.network.enabled && live !== "local";

  async function restart() {
    setRestartError(null);
    try {
      const { startedAt } = await request<{ startedAt: number }>("/api/restart", { method: "POST" });
      void waitForRestart(startedAt, setRestarting);
    } catch (e) {
      setRestartError((e as Error).message);
    }
  }

  return (
    <form className={styles.form} onSubmit={saveAll}>
      <section className={styles.group}>
        <div className={styles.groupHead}>
          <KeyRound size={16} aria-hidden />
          <h3>ComicK session cookie</h3>
          {settings.cookie.set ? (
            <span className={styles.status} data-ok="true">
              <CircleCheck size={13} aria-hidden /> Stored locally · {settings.cookie.length} characters
            </span>
          ) : (
            <span className={styles.status}>Not set yet</span>
          )}
        </div>
        <Field
          label={settings.cookie.set ? "Replace it" : "Cookie value"}
          hint="Paste the value of __Secure-comick-auth.session_token from your ComicK browser session."
          error={problems.cookie}
        >
          {(id, note) => (
            <div className={styles.secretControl}>
              <TextInput
                id={id}
                type={showCookie ? "text" : "password"}
                autoComplete="off"
                placeholder={settings.cookie.set ? "Leave empty to keep the saved one" : "Paste the cookie value here"}
                value={cookie}
                aria-describedby={note}
                aria-invalid={!!problems.cookie}
                onChange={(e) => setCookie(e.target.value)}
              />
              <Button
                className={styles.reveal}
                variant="ghost"
                size="sm"
                aria-label={showCookie ? "Hide cookie value" : "Show cookie value"}
                aria-pressed={showCookie}
                onClick={() => setShowCookie((value) => !value)}
              >
                {showCookie ? <EyeOff size={15} aria-hidden /> : <Eye size={15} aria-hidden />}
                {showCookie ? "Hide" : "Show"}
              </Button>
            </div>
          )}
        </Field>
        <p className={styles.help}>
          Saved on this computer in <code>.env</code>. The value is never shown again after save. See <code>docs/auth.md</code> for copy instructions.
        </p>
        {settings.cookie.set && (
          <div>
            <Button variant="ghost" size="sm" onClick={() => void submit({ cookie: "" })} disabled={busy}>
              <Trash2 size={14} aria-hidden /> Remove the saved cookie
            </Button>
          </div>
        )}
      </section>

      <section className={styles.group}>
        <div className={styles.groupHead}>
          <h3>Speed limits</h3>
        </div>
        <div className={styles.grid}>
          <Field label="Requests a second" hint={`Empty uses ${settings.defaults.uploadsPerSecond}. Uploads and deletes run in parallel up to this rate.`} error={problems.uploadsPerSecond}>
            {(id, note) => (
              <TextInput
                id={id}
                inputMode="decimal"
                placeholder={settings.defaults.uploadsPerSecond}
                value={uploads}
                aria-describedby={note}
                aria-invalid={!!problems.uploadsPerSecond}
                onChange={(e) => setUploads(e.target.value)}
              />
            )}
          </Field>
          <Field label="Requests a minute" hint={`Empty uses ${settings.defaults.requestsPerMinute}, ComicK's limit.`} error={problems.requestsPerMinute}>
            {(id, note) => (
              <TextInput
                id={id}
                inputMode="numeric"
                placeholder={settings.defaults.requestsPerMinute}
                value={requests}
                aria-describedby={note}
                aria-invalid={!!problems.requestsPerMinute}
                onChange={(e) => setRequests(e.target.value)}
              />
            )}
          </Field>
        </div>
      </section>

      <section className={styles.group}>
        <div className={styles.groupHead}>
          <Wifi size={16} aria-hidden />
          <h3>Network access</h3>
          {settings.network.enabled ? (
            <span className={styles.status}>Open to your network</span>
          ) : (
            <span className={styles.status} data-ok="true">
              <CircleCheck size={13} aria-hidden /> This computer only
            </span>
          )}
        </div>
        <SwitchField
          label="Let other devices on this network open it"
          hint="Phones and other computers on the same Wi-Fi or network, at this computer's address."
          checked={network}
          onChange={setNetwork}
        />
        {network && (
          <p className={styles.warning}>
            <TriangleAlert size={15} aria-hidden />
            <span>
              There&apos;s no login. Anyone on the network can see your account and runs, change these settings and run the tools with your
              cookie, including the Mass Deleter. Only turn it on for a network where you trust everyone.
            </span>
          </p>
        )}
        {reachable && settings.network.urls.length > 0 && (
          <p className={styles.help}>
            Other devices can open it at{" "}
            {settings.network.urls.map((url, i) => (
              <span key={url}>
                {i > 0 && ", "}
                <a href={url} target="_blank" rel="noreferrer">
                  {url.replace(/^http:\/\//, "")}
                </a>
              </span>
            ))}
            .
          </p>
        )}
        {needsRestart && (
          <div className={styles.restart}>
            <p className={styles.help}>
              {settings.network.enabled
                ? "Saved. The UI is still only listening on this computer until it restarts."
                : "Saved. Other devices are refused already, and a restart stops it listening on the network at all."}
            </p>
            <Button size="sm" onClick={() => void restart()}>
              <RotateCw size={14} aria-hidden /> Restart now
            </Button>
            {restartError && (
              <span className={styles.error} role="alert">
                {restartError}
              </span>
            )}
          </div>
        )}
      </section>

      <details className={styles.advanced} open={!!settings.apiBase || !!problems.apiBase}>
        <summary>Advanced</summary>
        <Field
          label="ComicK API address"
          hint="Only change this to test against your own ComicK server. The cookie is sent wherever this points."
          error={problems.apiBase}
        >
          {(id, note) => (
            <TextInput
              id={id}
              placeholder={settings.defaults.apiBase}
              value={apiBase}
              aria-describedby={note}
              aria-invalid={!!problems.apiBase}
              onChange={(e) => setApiBase(e.target.value)}
            />
          )}
        </Field>
      </details>

      <footer className={styles.footer}>
        {error && !Object.keys(problems).length && (
          <span className={styles.error} role="alert">
            {error}
          </span>
        )}
        {saved && !error && <span className={styles.saved}>Saved to .env</span>}
        {extra}
        <Button type="submit" variant="primary" loading={busy}>
          {saveLabel}
        </Button>
      </footer>
      {restarting && <RestartOverlay title="Restarting the UI" />}
    </form>
  );
}
