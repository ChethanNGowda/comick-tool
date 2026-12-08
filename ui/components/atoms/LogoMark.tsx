// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

export function LogoMark({ size = 32, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden focusable="false">
      <rect x="1" y="1" width="30" height="30" rx="6" fill="#1f2937" stroke="#374151" strokeWidth="1.5" />
      <path d="M8 9h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8V9Z" fill="none" stroke="#d1d5db" strokeWidth="2.2" strokeLinejoin="round" />
      <path d="M12.5 13v6M12.5 16l3.5-3M12.5 16l3.5 3" fill="none" stroke="#d1d5db" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
      <rect x="21" y="9" width="4.5" height="4.5" rx="1" fill="#f9fafb" />
      <rect x="21" y="15.5" width="4.5" height="7.5" rx="1" fill="#6b7280" />
    </svg>
  );
}
