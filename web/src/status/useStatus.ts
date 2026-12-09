import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import type { Health, Meta, Stats } from '../lib/types'

/** How often the page re-checks the API, in milliseconds. */
export const REFRESH_MS = 30_000

const poll = { refetchInterval: REFRESH_MS, retry: false, staleTime: 0, gcTime: 0 } as const

export function useStatusHealth() {
  return useQuery({ queryKey: ['status', 'health'], queryFn: () => api.get<Health>('/health'), ...poll })
}

export function useStatusMeta() {
  return useQuery({ queryKey: ['status', 'meta'], queryFn: () => api.get<Meta>('/api/v1/meta'), ...poll })
}

export function useStatusStats() {
  return useQuery({ queryKey: ['status', 'stats'], queryFn: () => api.get<Stats>('/api/v1/stats?days=7'), ...poll })
}

/** Whole seconds since `timestamp` (ms), re-rendered every second; null before the first check. */
export function useSecondsSince(timestamp: number): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [])
  return timestamp > 0 ? Math.max(0, Math.floor((now - timestamp) / 1000)) : null
}
