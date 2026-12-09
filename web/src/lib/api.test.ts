import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, qs, request } from './api'
import { needsSignIn } from '../market/auth'

describe('qs', () => {
  it('skips empty, null, undefined and false values', () => {
    expect(qs({ status: 'held', q: '', page: null, mine: false, limit: undefined })).toBe('?status=held')
  })

  it('returns an empty string when nothing is left', () => {
    expect(qs({})).toBe('')
  })

  it('encodes values and keeps numbers and true', () => {
    expect(qs({ q: 'maggi 70 g', limit: 20, open: true })).toBe('?q=maggi+70+g&limit=20&open=true')
  })
})

describe('request', () => {
  const store = new Map<string, string>()
  const fetchMock = vi.fn()

  beforeEach(() => {
    store.clear()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => store.set(k, v),
      removeItem: (k: string) => store.delete(k),
    })
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    fetchMock.mockReset()
    vi.unstubAllGlobals()
  })

  it('always sends the Bearer scheme so the browser never shows its own password dialog', async () => {
    fetchMock.mockResolvedValue(new Response('{"ok":true}', { status: 200 }))
    await request('/api/meta')
    const headers = fetchMock.mock.calls[0][1].headers as Headers
    expect(headers.get('Authorization')).toBe('Bearer')
  })

  it('sends the saved owner token', async () => {
    store.set('thokdesk.token', 'secret')
    fetchMock.mockResolvedValue(new Response('{}', { status: 200 }))
    await request('/api/orders')
    expect((fetchMock.mock.calls[0][1].headers as Headers).get('Authorization')).toBe('Bearer secret')
  })

  it('returns undefined for 204 No Content', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }))
    await expect(request('/api/orders/1/approve')).resolves.toBeUndefined()
  })

  it('turns a FastAPI error body into an ApiError with its detail', async () => {
    fetchMock.mockResolvedValue(new Response('{"detail":"Order is on hold"}', { status: 409 }))
    const err = (await request('/api/orders/1/approve').catch((e: unknown) => e)) as ApiError
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(409)
    expect(err.message).toBe('Order is on hold')
  })

  it('uses the first validation message from a 422 body', async () => {
    fetchMock.mockResolvedValue(
      new Response('{"detail":[{"msg":"qty must be positive","loc":["body","qty"]}]}', { status: 422 }),
    )
    const err = (await request('/api/orders').catch((e: unknown) => e)) as ApiError
    expect(err.message).toBe('qty must be positive')
  })

  it('asks for sign-in only on 401', async () => {
    fetchMock.mockResolvedValue(new Response('not json', { status: 401, statusText: 'Unauthorized' }))
    const err = (await request('/api/orders').catch((e: unknown) => e)) as ApiError
    expect(needsSignIn(err)).toBe(true)
    expect(needsSignIn(new ApiError(403, 'Forbidden'))).toBe(false)
    expect(needsSignIn(new Error('network'))).toBe(false)
  })
})
