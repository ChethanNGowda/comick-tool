// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

export function LogoMark({ size = 32, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden focusable="false">
      <rect width="32" height="32" rx="8" fill="#38b8ae" />
      <path d="M9 10.5h14M9 16h14M9 21.5h8" fill="none" stroke="#06201d" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  );
}
