import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useShop } from '../console/shop'
import { api, qs } from './api'
import type {
  CustomerDetail,
  DecisionResult,
  Health,
  Meta,
  OrderDetail,
  OrderSummary,
  Paged,
  SellerDesk,
  Sku,
  Stats,
  Storefronts,
} from './types'

export function useMeta() {
  return useQuery({ queryKey: ['meta'], queryFn: () => api.get<Meta>('/api/v1/meta'), staleTime: 30_000 })
}

export function useQueue() {
  const { shop } = useShop()
  return useQuery({
    queryKey: ['queue', shop],
    queryFn: () => api.get<Paged<OrderSummary>>(`/api/v1/queue${qs({ storefront: shop })}`),
    refetchInterval: 20_000,
  })
}

/** The demo storefronts with their numbered, priced items (the buyer page). */
export function useStorefronts() {
  return useQuery({
    queryKey: ['marketplace', 'storefronts'],
    queryFn: () => api.get<Storefronts>('/api/v1/marketplace/storefronts'),
    staleTime: 60_000,
  })
}

/** Guest demo orders waiting for the seller and the latest decided (the seller page). */
export function useSellerDesk(storefront: string | null = null) {
  return useQuery({
    queryKey: ['marketplace', 'seller', storefront],
    queryFn: () => api.get<SellerDesk>(`/api/v1/marketplace/seller${qs({ storefront })}`),
    refetchInterval: 5_000,
  })
}

export function useOrders(params: { status?: string; customer_id?: string; limit?: number; offset?: number } = {}) {
  const { shop } = useShop()
  return useQuery({
    queryKey: ['orders', params, shop],
    queryFn: () => api.get<Paged<OrderSummary>>(`/api/v1/orders${qs({ ...params, storefront: shop })}`),
  })
}

export function useOrder(id: string | undefined) {
  return useQuery({
    queryKey: ['orders', 'detail', id],
    queryFn: () => api.get<OrderDetail>(`/api/v1/orders/${id}`),
    enabled: !!id,
  })
}

export function useStats(days = 30) {
  const { shop } = useShop()
  return useQuery({
    queryKey: ['stats', days, shop],
    queryFn: () => api.get<Stats>(`/api/v1/stats${qs({ days, storefront: shop })}`),
  })
}

/** Deployed desk liveness for the landing strip; polled every 60 s, no retries so failure shows. */
export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: () => api.get<Health>('/health'),
    refetchInterval: 60_000,
    retry: false,
  })
}

/** Last 7 days of stats for the landing strip; polled every 60 s. */
export function useLiveStats() {
  return useQuery({
    queryKey: ['stats', 'live'],
    queryFn: () => api.get<Stats>('/api/v1/stats?days=7'),
    refetchInterval: 60_000,
    retry: false,
  })
}

export function useCustomer(id: string | undefined) {
  return useQuery({
    queryKey: ['customers', 'detail', id],
    queryFn: () => api.get<CustomerDetail>(`/api/v1/customers/${id}`),
    enabled: !!id,
  })
}

/** Approve or reject: queued server-side as a signed owner tap for this exact version. */
export function useDecision() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { orderId: string; decision: 'approve' | 'reject'; version: number; target?: 'order' | 'price' }) =>
      api.post<DecisionResult>(`/api/v1/orders/${v.orderId}/decision`, {
        decision: v.decision,
        version: v.version,
        target: v.target ?? 'order',
      }),
    onSettled: () => {
      // The pipeline applies the tap on its worker; refresh shortly after.
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ['queue'] })
        qc.invalidateQueries({ queryKey: ['orders'] })
        qc.invalidateQueries({ queryKey: ['stats'] })
        qc.invalidateQueries({ queryKey: ['marketplace', 'seller'] })
      }, 1500)
    },
  })
}

/** Dispatch an approved order or record delivery of a dispatched one. 409 on a stale version. */
export function useFulfilment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { orderId: string; step: 'dispatch' | 'deliver'; version: number }) =>
      api.post<OrderSummary>(`/api/v1/orders/${v.orderId}/${v.step}`, { expected_version: v.version }),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['orders'] })
      qc.invalidateQueries({ queryKey: ['stats'] })
    },
  })
}

export function useKillSwitch() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (on: boolean) => api.post('/api/v1/kill-switch', { on }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['meta'] }),
  })
}

export interface InboundText {
  text: string | null
  kind: string
  at: string
}

/**
 * The messages shops actually sent, keyed by message id. Orders keep only the ids of the
 * messages they came from; the audit log keeps the text.
 */
export function useInbound() {
  return useQuery({
    queryKey: ['audit', 'inbound'],
    queryFn: async () => {
      const res = await api.get<{ items: { at: string; payload: Record<string, unknown> }[] }>(
        '/api/v1/audit?event=inbound&limit=500',
      )
      const map = new Map<string, InboundText>()
      for (const e of res.items) {
        const id = e.payload.message_id
        if (typeof id === 'string')
          map.set(id, {
            text: typeof e.payload.text === 'string' ? e.payload.text : null,
            kind: String(e.payload.kind ?? 'text'),
            at: e.at,
          })
      }
      return map
    },
    staleTime: 5_000,
  })
}

/** Every SKU name by id, for showing match candidates and edit choices. */
export function useSkuNames() {
  return useQuery({
    queryKey: ['catalogue', 'names'],
    queryFn: async () => {
      const map = new Map<string, Sku>()
      for (let offset = 0; offset < 2000; offset += 200) {
        const page = await api.get<Paged<Sku>>(`/api/v1/catalogue?limit=200&offset=${offset}`)
        page.items.forEach((s) => map.set(s.sku_id, s))
        if (page.items.length < 200) break
      }
      return map
    },
    staleTime: 5 * 60_000,
  })
}

const GUESTS_KEY = 'thokdesk.console.showGuests'

/** Whether the console lists guest WhatsApp demo orders (hidden by default, remembered). */
export function useShowGuests(): [boolean, (show: boolean) => void] {
  const [show, setShow] = useState(() => {
    try {
      return localStorage.getItem(GUESTS_KEY) === '1'
    } catch {
      return false
    }
  })
  function set(next: boolean) {
    setShow(next)
    try {
      localStorage.setItem(GUESTS_KEY, next ? '1' : '0')
    } catch {
      /* remembered for this visit only */
    }
  }
  return [show, set]
}
