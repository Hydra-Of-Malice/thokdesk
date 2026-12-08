import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Copy, ArrowUpRight } from 'lucide-react'
import { api } from '../lib/api'
import { time } from '../lib/format'
import type { AuditEntry } from '../lib/types'
import { Loading, useToast } from '../components/ui'

type Highlight = (code: string) => string

let highlighter: Promise<Highlight> | null = null

/** Shiki with only the JSON grammar and one light theme, loaded on first use. */
function loadHighlighter(): Promise<Highlight> {
  highlighter ??= (async () => {
    const [{ createHighlighterCore }, { createJavaScriptRegexEngine }] = await Promise.all([
      import('shiki/core'),
      import('shiki/engine/javascript'),
    ])
    const core = await createHighlighterCore({
      themes: [import('@shikijs/themes/github-light')],
      langs: [import('@shikijs/langs/json')],
      engine: createJavaScriptRegexEngine(),
    })
    return (code: string) => core.codeToHtml(code, { lang: 'json', theme: 'github-light' })
  })()
  return highlighter
}

/** The stored order exactly as GET /orders/{id}.json returns it, highlighted. */
export function OrderJson({ orderId, audit }: { orderId: string; audit?: AuditEntry[] }) {
  const toast = useToast()
  const record = useQuery({
    queryKey: ['orders', 'json', orderId],
    queryFn: () => api.get<unknown>(`/orders/${encodeURIComponent(orderId)}.json`),
  })
  const text = record.data === undefined ? '' : JSON.stringify(record.data, null, 2)
  const [html, setHtml] = useState<{ text: string; html: string } | null>(null)

  useEffect(() => {
    if (!text) return
    let alive = true
    loadHighlighter()
      .then((highlight) => alive && setHtml({ text, html: highlight(text) }))
      .catch(() => {
        /* the plain text below stays */
      })
    return () => {
      alive = false
    }
  }, [text])

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      toast('Order JSON copied', 'quiet')
    } catch {
      toast('Could not copy. Use Open raw instead.', 'khata')
    }
  }

  const sent = (audit ?? []).filter((a) => a.event === 'outbound' && a.payload.owner !== true)

  return (
    <div className="ojson">
      <div className="ojson-bar">
        <span className="ojson-title">
          <code>/orders/{orderId}.json</code>
        </span>
        <span className="ojson-actions">
          <button type="button" className="btn btn-sm btn-quiet" onClick={copy} disabled={!text}>
            <Copy aria-hidden /> Copy
          </button>
          <a className="btn btn-sm btn-ghost" href={`/orders/${encodeURIComponent(orderId)}.json`} target="_blank" rel="noreferrer">
            Open raw <ArrowUpRight aria-hidden />
          </a>
        </span>
      </div>
      {record.isLoading && <Loading label="Loading the order record" />}
      {record.error && <p className="ojson-error">Could not load the order record.</p>}
      {text &&
        (html?.text === text ? (
          <div className="ojson-code" tabIndex={0} aria-label="Order record as JSON" dangerouslySetInnerHTML={{ __html: html.html }} />
        ) : (
          <pre className="ojson-code" tabIndex={0} aria-label="Order record as JSON">
            {text}
          </pre>
        ))}
      {audit && (
        <div className="ojson-sent">
          <h4>Messages sent to the shop for this order</h4>
          {sent.length === 0 ? (
            <p>None yet.</p>
          ) : (
            <ol>
              {sent.map((a) => (
                <li key={a.seq}>
                  <span className="ojson-meta">
                    <time>{time(a.at)}</time> {String(a.payload.kind ?? 'message')}
                    {a.payload.released === false ? ', held by the gate' : ', passed the gate'}
                  </span>
                  <span className="ojson-msg">{String(a.payload.text ?? '')}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </div>
  )
}
