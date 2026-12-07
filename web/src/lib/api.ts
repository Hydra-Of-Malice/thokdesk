// A thin client for the owner API. Every call carries the owner token when one is saved;
// an offline install needs none. VITE_API_BASE points a deployed build at another origin.

const BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, '') ?? ''
// The live event stream can come straight from the API service: a rewriting proxy in front of
// it (such as the static site's) buffers the whole stream before sending any of it.
const EVENTS_BASE = (import.meta.env.VITE_EVENTS_BASE as string | undefined)?.replace(/\/$/, '') ?? BASE
const TOKEN_KEY = 'thokdesk.token'

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, message: string, detail?: unknown) {
    super(message)
    this.status = status
    this.detail = detail
  }
}

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

export function setToken(token: string) {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

export function url(path: string): string {
  return `${BASE}${path}`
}

function headers(extra?: HeadersInit): Headers {
  const h = new Headers(extra)
  // Always send the Bearer scheme, even with no token saved: the server then answers 401
  // without a Basic challenge, so the browser never opens its own password dialog.
  const token = getToken()
  h.set('Authorization', token ? `Bearer ${token}` : 'Bearer')
  return h
}

async function readError(res: Response): Promise<ApiError> {
  let detail: unknown = null
  let message = res.statusText || `Request failed (${res.status})`
  try {
    const body = await res.json()
    detail = body?.detail ?? body
    if (typeof detail === 'string') message = detail
    else if (Array.isArray(detail) && detail[0]?.msg) message = detail[0].msg
  } catch {
    /* body was not JSON */
  }
  return new ApiError(res.status, message, detail)
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(url(path), { ...init, headers: headers(init.headers) })
  if (!res.ok) throw await readError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body ?? {}),
    }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  del: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
  form: <T>(path: string, form: FormData) => request<T>(path, { method: 'POST', body: form }),
}

/**
 * Fetch a file with the owner token and hand it to the browser as a download. Returns the
 * response headers. `skip` can look at them first and decline to save (an empty export).
 */
export async function download(path: string, fallbackName: string, skip?: (h: Headers) => boolean): Promise<Headers> {
  const res = await fetch(url(path), { headers: headers() })
  if (!res.ok) throw await readError(res)
  const blob = await res.blob()
  if (skip?.(res.headers)) return res.headers
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? fallbackName
  const href = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = href
  a.download = name
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
  return res.headers
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '' || v === false) continue
    p.set(k, String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

/**
 * Server-sent events over fetch, so the Authorization header can be sent (EventSource
 * cannot set headers). Reconnects from the last seen id until the signal aborts.
 */
export async function streamEvents(
  onEvent: (event: string, data: unknown) => void,
  signal: AbortSignal,
  onStatus?: (live: boolean) => void,
) {
  let last: string | null = null
  while (!signal.aborted) {
    try {
      const res = await fetch(`${EVENTS_BASE}/api/v1/events${last ? `?after=${last}` : ''}`, {
        headers: headers({ Accept: 'text/event-stream' }),
        signal,
      })
      if (!res.ok || !res.body) throw new Error(`events ${res.status}`)
      onStatus?.(true)
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += value
        let cut = buffer.indexOf('\n\n')
        while (cut !== -1) {
          const block = buffer.slice(0, cut)
          buffer = buffer.slice(cut + 2)
          let event = 'message'
          let data = ''
          for (const line of block.split('\n')) {
            if (line.startsWith('event:')) event = line.slice(6).trim()
            else if (line.startsWith('data:')) data += line.slice(5).trim()
            else if (line.startsWith('id:')) last = line.slice(3).trim()
          }
          if (data) {
            try {
              onEvent(event, JSON.parse(data))
            } catch {
              onEvent(event, data)
            }
          }
          cut = buffer.indexOf('\n\n')
        }
      }
    } catch {
      if (signal.aborted) return
      onStatus?.(false)
    }
    await new Promise((r) => setTimeout(r, 2000))
  }
}
