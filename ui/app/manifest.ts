// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026

import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "ComicK Tools",
    short_name: "ComicK Tools",
    description: "Bulk tools for ComicK, run from your own computer.",
    start_url: "/",
    display: "standalone",
    background_color: "#0b1015",
    theme_color: "#38b8ae",
    icons: [
      {
        src: "/icon-192.png",
        sizes: "192x192",
        type: "image/png",
      },
      {
        src: "/icon-512.png",
        sizes: "512x512",
        type: "image/png",
      },
    ],
  };
}
