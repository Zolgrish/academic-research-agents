import type { ReactNode } from 'react'

const icon = (shape: ReactNode) => () => (
  <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0">
    {shape}
  </svg>
)

export const WarningIcon = icon(<path d="M10 2.5 18.5 17h-17L10 2.5ZM10 8v4M10 14.6v.1" />)
export const DownloadIcon = icon(<path d="M10 3v9.5M6 9l4 4 4-4M3.5 17h13" />)
export const CloseIcon = icon(<path d="m5 5 10 10M15 5 5 15" />)
export const BackIcon = icon(<path d="M16 10H4M9 5l-5 5 5 5" />)
