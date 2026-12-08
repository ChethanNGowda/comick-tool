// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

"use client";

import { useCallback, useEffect, useState } from "react";
import { RawEditor } from "@/features/files/components/RawEditor";
import { useToolFile } from "@/features/files/useToolFile";
import type { StepStatus } from "@/types/steps";
import type { ViewProps } from "./types";

export function PlainTextFile({ toolId, file, refreshKey, held, onStatus }: ViewProps) {
  const { data, loading, error, revalidate } = useToolFile(toolId, file.path);
  const [dirty, setDirty] = useState(false);
  const onDirtyChange = useCallback((value: boolean) => setDirty(value), []);

  useEffect(() => {
    if (refreshKey) void revalidate();
  }, [refreshKey, revalidate]);

  useEffect(() => {
    let status: StepStatus;
    if (loading) status = { state: "pending", text: "Loading", ready: false };
    else if (error) status = { state: "error", text: "Could not load file", ready: false };
    else if (held) status = { state: "blocked", text: "Waiting for previous step", ready: false };
    else if (!data?.exists || !data.content.trim()) {
      status = { state: "blocked", text: "Paste and save content to continue", ready: false };
    } else if (dirty) {
      status = { state: "pending", text: "Save changes to continue", ready: false };
    } else {
      status = {
        state: "done",
        text: `${file.label} saved`,
        ready: true,
        replaceWarning: `This rewrites ${file.path}; any edits to its contents will be replaced.`,
      };
    }

    onStatus({ ...status, modifiedAt: data?.modifiedAt ?? null });
  }, [data?.content, data?.exists, data?.modifiedAt, dirty, error, file.label, file.path, held, loading, onStatus]);

  if (held) return <p>{held}</p>;

  return <RawEditor toolId={toolId} file={file} refreshKey={refreshKey} onDirtyChange={onDirtyChange} />;
}
