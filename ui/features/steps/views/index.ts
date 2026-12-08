// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

import type { ComponentType } from "react";
import { CrunchyrollInput } from "./CrunchyrollInput";
import { CharacterPreview } from "./CharacterPreview";
import { EpisodeList } from "./EpisodeList";
import { ImdbInput } from "./ImdbInput";
import { PlainTextFile } from "./PlainTextFile";
import type { ViewProps } from "./types";

// A tool.json step names its view as a string. Adding a view means adding
// a component here and using its name in the manifest.
export const stepViews: Record<string, ComponentType<ViewProps>> = {
  "character-preview": CharacterPreview,
  "crunchyroll-input": CrunchyrollInput,
  "imdb-input": ImdbInput,
  "episode-list": EpisodeList,
  "plain-text-file": PlainTextFile,
};

export type { ViewProps };
