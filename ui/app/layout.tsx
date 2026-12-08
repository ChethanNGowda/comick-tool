// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

import type { Metadata, Viewport } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans, Space_Grotesk } from "next/font/google";
import { CopyrightNotice } from "@/components/atoms/CopyrightNotice";
import { SmoothScroll } from "@/components/atoms/SmoothScroll";
import { Toaster } from "@/components/organisms/Toaster";
import { site } from "@/config/site";
import "./globals.css";

const plusJakarta = Plus_Jakarta_Sans({ subsets: ["latin"], variable: "--font-jakarta", preload: false });
const spaceGrotesk = Space_Grotesk({ subsets: ["latin"], variable: "--font-grotesk", preload: false });
const jetbrainsMono = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains", preload: false });

export const metadata: Metadata = {
  title: site.name,
  description: site.description,
  applicationName: site.name,
};

export const viewport: Viewport = {
  themeColor: "#1f2937",
  colorScheme: "dark",
  viewportFit: "cover",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${plusJakarta.variable} ${spaceGrotesk.variable} ${jetbrainsMono.variable}`}>
      <body>
        <CopyrightNotice />
        <SmoothScroll />
        <Toaster>{children}</Toaster>
      </body>
    </html>
  );
}
