// Console-only helpers, hooks and response shapes that the shared lib does not carry.

import { useCallback, useState, useSyncExternalStore } from 'react'
import type { Meta } from '../lib/types'

/** The seeded demo distributor carries "(synthetic demo)" in its name. */
export function isSynthetic(meta: Meta | undefined): boolean {
  return !!meta && /synthetic/i.test(meta.distributor)
}

export function distributorName(meta: Meta | undefined): string {
  return meta?.distributor.replace(/\s*\(synthetic demo\)/i, '') ?? 'ThokDesk'
}

export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = window.matchMedia(query)
      mq.addEventListener('change', notify)
      return () => mq.removeEventListener('change', notify)
    },
    () => window.matchMedia(query).matches,
    () => false,
  )
}

/** A one-way flag kept in localStorage, such as "this tip was dismissed". */
export function useStoredFlag(key: string): [boolean, () => void] {
  const [on, setOn] = useState(() => {
    try {
      return localStorage.getItem(key) === '1'
    } catch {
      return false
    }
  })
  const set = useCallback(() => {
    setOn(true)
    try {
      localStorage.setItem(key, '1')
    } catch {
      /* private mode: the flag lasts for this visit */
    }
  }, [key])
  return [on, set]
}

/** Quote a value for a CSV cell and keep spreadsheet apps from reading it as a formula. */
function cell(v: string | number | null | undefined): string {
  let s = v === null || v === undefined ? '' : String(v)
  if (typeof v === 'string' && /^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/** Build a CSV in the browser and hand it over as a download. */
export function saveCsv(name: string, header: string[], rows: (string | number | null | undefined)[][]) {
  const text = [header, ...rows].map((r) => r.map(cell).join(',')).join('\r\n')
  const blob = new Blob(['﻿', text], { type: 'text/csv;charset=utf-8' })
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}
