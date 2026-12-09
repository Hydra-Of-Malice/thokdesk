import clsx from 'clsx'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Search, X } from 'lucide-react'
import { Button, Empty, ErrorNote, Field, Loading, PageHeader, Panel, Tabs, Tag, useToast } from '../../components/ui'
import { api, qs } from '../../lib/api'
import { humanize, n } from '../../lib/format'
import type { Tone } from '../../lib/format'
import { useMeta } from '../../lib/queries'
import { useShop } from '../shop'
import type { Paged, Sku, SkuDetail } from '../../lib/types'
import { saveCsv } from '../data'
import './stock.css'

interface Together {
  sku_id: string
  name: string
  shops_buying_both: number
  lift: number
}

type Health = 'out' | 'low' | 'ok'

function health(sku: Sku): Health {
  if (sku.stock.available_pieces <= 0) return 'out'
  if (sku.stock.available_pieces < sku.pieces_per_case) return 'low'
  return 'ok'
}

const HEALTH: Record<Health, { label: string; tone: Tone }> = {
  out: { label: 'Out', tone: 'khata' },
  low: { label: 'Low', tone: 'haldi' },
  ok: { label: 'In stock', tone: 'patti' },
}

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return v
}

/** Pieces shown the way the godown counts them: whole cases (peti) and loose pieces. */
function Qty({ pieces, perCase, total = true }: { pieces: number; perCase: number; total?: boolean }) {
  const per = Math.max(1, perCase)
  const cases = Math.floor(Math.max(0, pieces) / per)
  const loose = Math.max(0, pieces) - cases * per
  return (
    <span className="st-qty">
      <span className="st-qty-main">
        {cases > 0 && (
          <>
            <b>{n(cases)}</b> {cases === 1 ? 'case' : 'cases'}
          </>
        )}
        {cases > 0 && loose > 0 && ' + '}
        {(loose > 0 || cases === 0) && (
          <>
            <b>{n(loose)}</b> pcs
          </>
        )}
      </span>
      {total && cases > 0 && <span className="st-qty-sub">{n(pieces)} pieces</span>}
    </span>
  )
}

/** On-hand split into reserved (for approved orders) and free to sell. */
function Split({ sku }: { sku: Sku }) {
  const { on_hand_pieces: onHand, reserved_pieces: reserved, available_pieces: free } = sku.stock
  const h = health(sku)
  const resShare = onHand > 0 ? Math.min(1, reserved / onHand) : 0
  return (
    <div
      className={clsx('st-split', `is-${h}`)}
      role="img"
      aria-label={`${n(onHand)} on hand: ${n(reserved)} reserved, ${n(free)} free`}
      title={`${n(onHand)} on hand, ${n(reserved)} reserved, ${n(free)} free`}
    >
      {onHand > 0 ? (
        <div className="st-split-bar">
          {reserved > 0 && <span className="st-split-res" style={{ width: `max(3px, ${resShare * 100}%)` }} />}
          <span className="st-split-free" />
        </div>
      ) : (
        <div className="st-split-empty" />
      )}
    </div>
  )
}

/** Search the catalogue and pick one SKU. Arrow keys move, Enter picks, Esc closes. */
export function SkuSearch({
  onPick,
  placeholder = 'Search products',
  label = 'Product',
  exclude = [],
}: {
  onPick: (sku: Sku) => void
  placeholder?: string
  label?: string
  exclude?: string[]
}) {
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const q = useDebounced(text.trim(), 200)
  const listId = useId()
  const found = useQuery({
    queryKey: ['catalogue', 'search', q],
    queryFn: () => api.get<Paged<Sku>>(`/api/v1/catalogue${qs({ q, limit: 10 })}`),
    enabled: q.length > 0,
    staleTime: 30_000,
  })
  const items = (found.data?.items ?? []).filter((s) => !exclude.includes(s.sku_id)).slice(0, 8)
  const show = open && q.length > 0

  function pick(sku: Sku) {
    onPick(sku)
    setText('')
    setOpen(false)
    setActive(0)
  }

  function onKey(e: ReactKeyboardEvent<HTMLInputElement>) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setOpen(true)
      setActive((a) => Math.min(items.length - 1, a + 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActive((a) => Math.max(0, a - 1))
    } else if (e.key === 'Enter') {
      if (show && items[active]) {
        e.preventDefault()
        pick(items[active])
      }
    } else if (e.key === 'Escape') {
      if (show) {
        e.stopPropagation()
        setOpen(false)
      }
    }
  }

  return (
    <div className="st-search">
      <Search className="st-search-icon" aria-hidden />
      <input
        className="input"
        type="search"
        role="combobox"
        aria-label={label}
        aria-expanded={show}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={show && items[active] ? `${listId}-${active}` : undefined}
        placeholder={placeholder}
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          setOpen(true)
          setActive(0)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 150)}
        onKeyDown={onKey}
      />
      {show && (
        <ul className="st-search-list" role="listbox" id={listId}>
          {found.isLoading && <li className="st-search-note">Looking…</li>}
          {!found.isLoading && items.length === 0 && <li className="st-search-note">Nothing matches “{q}”.</li>}
          {items.map((s, i) => (
            <li
              key={s.sku_id}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={clsx(i === active && 'is-active')}
              onMouseDown={(e) => {
                e.preventDefault()
                pick(s)
              }}
              onMouseEnter={() => setActive(i)}
            >
              <span>{s.name}</span>
              <span className="st-search-meta">
                {s.brand}, {n(s.pieces_per_case)} per case
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export default function Stock() {
  const meta = useMeta()
  const [text, setText] = useState('')
  const [category, setCategory] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const q = useDebounced(text.trim())

  const { shop } = useShop()
  const params = { q, category, limit: 200, storefront: shop }
  const list = useQuery({
    queryKey: ['catalogue', 'list', params],
    queryFn: () => api.get<Paged<Sku>>(`/api/v1/catalogue${qs(params)}`),
    placeholderData: (prev) => prev,
  })

  const all = useMemo(() => list.data?.items ?? [], [list.data])
  const rows = useMemo(() => (lowOnly ? all.filter((s) => health(s) !== 'ok') : all), [all, lowOnly])
  const counts = useMemo(() => {
    let out = 0
    let low = 0
    let reservedSkus = 0
    for (const s of all) {
      const h = health(s)
      if (h === 'out') out++
      else if (h === 'low') low++
      if (s.stock.reserved_pieces > 0) reservedSkus++
    }
    return { out, low, reservedSkus }
  }, [all])

  return (
    <div className="st-page">
      <PageHeader
        title="Stock"
        lead="What is in the godown right now. Reserved stock is already promised to approved orders; only what is free can go on a new order."
      >
        <LowStockCsv />
      </PageHeader>

      <div className="st-register" aria-label="Stock summary">
        <div>
          <span className="figure-sm">{n(all.length)}</span>
          <span className="muted small">products{q || category ? ' in this view' : ''}</span>
        </div>
        <div className="is-khata">
          <span className="figure-sm">{n(counts.out)}</span>
          <span className="muted small">out of stock</span>
        </div>
        <div className="is-haldi">
          <span className="figure-sm">{n(counts.low)}</span>
          <span className="muted small">under one case</span>
        </div>
        <div>
          <span className="figure-sm">{n(counts.reservedSkus)}</span>
          <span className="muted small">with stock reserved</span>
        </div>
      </div>

      <div className="toolbar st-toolbar">
        <div className="st-search">
          <Search className="st-search-icon" aria-hidden />
          <input
            className="input"
            type="search"
            aria-label="Search stock"
            placeholder="Search by name, brand or what shops call it"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        <select className="input st-select" aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">All categories</option>
          {(meta.data?.categories ?? []).map((c) => (
            <option key={c} value={c}>
              {humanize(c)}
            </option>
          ))}
        </select>
        <label className={clsx('st-toggle', lowOnly && 'is-on')}>
          <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} />
          <span className="st-toggle-box" aria-hidden />
          Low or out only
        </label>
      </div>

      {list.isError ? (
        <ErrorNote error={list.error} retry={() => list.refetch()} />
      ) : list.isLoading ? (
        <Loading label="Counting stock" />
      ) : rows.length === 0 ? (
        <Panel>
          <Empty title={lowOnly ? 'Nothing is running low' : 'No products match'}>
            {lowOnly
              ? 'Every product here has at least one full case free to sell.'
              : 'Try a shorter search, or clear the category.'}
          </Empty>
        </Panel>
      ) : (
        <Panel flush>
          <div className="table-wrap">
            <table className="table st-table">
              <thead>
                <tr>
                  <th>Product</th>
                  <th className="st-hide-sm">Category</th>
                  <th className="right st-hide-sm">MRP</th>
                  <th className="right">Free to sell</th>
                  <th className="right st-hide-md">Reserved</th>
                  <th className="st-hide-md">
                    <span className="st-key">
                      <i className="st-key-res" /> reserved <i className="st-key-free" /> free
                    </span>
                  </th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const h = health(s)
                  return (
                    <tr key={s.sku_id} className={clsx('st-row', selected === s.sku_id && 'is-picked')} onClick={() => setSelected(s.sku_id)}>
                      <td>
                        <button className="st-name" onClick={(e) => {
                            e.stopPropagation()
                            setSelected(s.sku_id)
                          }}>
                          {s.name}
                        </button>
                        <span className="st-sub">
                          {s.brand}, {s.pack_size}, {n(s.pieces_per_case)} per case
                        </span>
                      </td>
                      <td className="st-hide-sm muted">{humanize(s.category)}</td>
                      <td className="right st-hide-sm num">{s.mrp.display}</td>
                      <td className="right">
                        <Qty pieces={s.stock.available_pieces} perCase={s.pieces_per_case} />
                      </td>
                      <td className="right st-hide-md">
                        {s.stock.reserved_pieces > 0 ? (
                          <Qty pieces={s.stock.reserved_pieces} perCase={s.pieces_per_case} total={false} />
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td className="st-hide-md st-split-cell">
                        <Split sku={s} />
                      </td>
                      <td>
                        <Tag tone={HEALTH[h].tone}>{HEALTH[h].label}</Tag>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {selected && <SkuDrawer skuId={selected} onClose={() => setSelected(null)} onOpen={setSelected} />}
    </div>
  )
}

// Drawer ---------------------------------------------------------------------------------

function SkuDrawer({ skuId, onClose, onOpen }: { skuId: string; onClose: () => void; onOpen: (id: string) => void }) {
  const panel = useRef<HTMLDivElement>(null)
  const titleId = useId()
  const detail = useQuery({
    queryKey: ['catalogue', 'detail', skuId],
    queryFn: () => api.get<SkuDetail>(`/api/v1/catalogue/${encodeURIComponent(skuId)}`),
  })

  const close = useRef(onClose)
  useEffect(() => {
    close.current = onClose
  }, [onClose])

  useEffect(() => {
    const back = document.activeElement as HTMLElement | null
    panel.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close.current()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      back?.focus?.()
    }
  }, [])

  useEffect(() => {
    panel.current?.scrollTo({ top: 0 })
  }, [skuId])

  const sku = detail.data

  return (
    <div className="st-drawer-root">
      <div className="st-scrim" onClick={onClose} aria-hidden />
      <div className="st-drawer" role="dialog" aria-modal="true" aria-labelledby={titleId} ref={panel} tabIndex={-1}>
        <div className="st-drawer-head">
          <div>
            <h2 id={titleId}>{sku?.name ?? 'Product'}</h2>
            {sku && (
              <p className="muted small">
                {sku.brand}, {sku.pack_size}, {humanize(sku.category)}, <span className="mono">{sku.sku_id}</span>
              </p>
            )}
          </div>
          <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close">
            <X />
          </Button>
        </div>

        {detail.isError ? (
          <ErrorNote error={detail.error} retry={() => detail.refetch()} />
        ) : !sku ? (
          <Loading />
        ) : (
          <div className="st-drawer-body">
            <section className="st-levels" aria-label="Stock levels">
              <div>
                <span className="small muted">On hand</span>
                <Qty pieces={sku.stock.on_hand_pieces} perCase={sku.pieces_per_case} />
              </div>
              <div>
                <span className="small muted">Reserved</span>
                <Qty pieces={sku.stock.reserved_pieces} perCase={sku.pieces_per_case} />
              </div>
              <div className={`is-${health(sku)}`}>
                <span className="small muted">Free to sell</span>
                <Qty pieces={sku.stock.available_pieces} perCase={sku.pieces_per_case} />
              </div>
            </section>

            {sku.aliases.length > 0 && (
              <section>
                <h3>What shops call it</h3>
                <ul className="st-aliases">
                  {sku.aliases.map((a) => (
                    <li key={a}>{a}</li>
                  ))}
                </ul>
              </section>
            )}

            <section>
              <h3>Prices</h3>
              <div className="st-prices">
                {sku.prices.map((p) => (
                  <div key={p.price_list_id} className="st-price">
                    <strong>{p.price_list}</strong>
                    <dl className="dl">
                      {p.list.map((l) => (
                        <div key={l.unit} className="st-dl-row">
                          <dt>Per {l.unit}</dt>
                          <dd className="num">{l.display}</dd>
                        </div>
                      ))}
                      {p.slabs.map((s, i) => (
                        <div key={i} className="st-dl-row is-slab">
                          <dt>
                            {n(s.min_qty ?? 0)}+ {s.unit ?? 'case'}
                            {(s.min_qty ?? 0) === 1 ? '' : 's'}
                          </dt>
                          <dd className="num">{s.display ?? '—'}</dd>
                        </div>
                      ))}
                    </dl>
                  </div>
                ))}
              </div>
              <dl className="dl st-facts">
                <dt>MRP</dt>
                <dd className="num">{sku.mrp.display}</dd>
                <dt>Minimum order</dt>
                <dd>
                  {sku.moq.length
                    ? sku.moq.map((m) => `${n(m.min_qty)} ${m.unit}${m.min_qty === 1 ? '' : 's'}`).join(', ')
                    : 'No minimum'}
                </dd>
                <dt>Pack</dt>
                <dd>
                  {n(sku.pieces_per_case)} per case
                  {sku.pieces_per_inner ? `, ${n(sku.pieces_per_inner)} per inner` : ''}
                  {sku.pieces_per_strip ? `, ${n(sku.pieces_per_strip)} per strip` : ''}
                </dd>
                <dt>GST</dt>
                <dd>{sku.gst_percent}%</dd>
                <dt>HSN</dt>
                <dd className="num">{sku.hsn}</dd>
              </dl>
            </section>

            <AdjustForm sku={sku} />

            <Together skuId={sku.sku_id} onOpen={onOpen} />
          </div>
        )}
      </div>
    </div>
  )
}

function AdjustForm({ sku }: { sku: SkuDetail }) {
  const toast = useToast()
  const qc = useQueryClient()
  const [mode, setMode] = useState<'delta' | 'set'>('delta')
  const [unit, setUnit] = useState<'pieces' | 'cases'>('pieces')
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')

  const value = Number(amount)
  const pieces = Number.isFinite(value) ? Math.round(value * (unit === 'cases' ? sku.pieces_per_case : 1)) : NaN
  const valid = amount.trim() !== '' && Number.isFinite(pieces) && (mode === 'set' ? pieces >= 0 : pieces !== 0) && reason.trim().length >= 3
  const after = mode === 'set' ? pieces : sku.stock.on_hand_pieces + pieces

  const adjust = useMutation({
    mutationFn: () =>
      api.post(`/api/v1/stock/${encodeURIComponent(sku.sku_id)}/adjust`, {
        ...(mode === 'set' ? { set_on_hand: pieces } : { delta_pieces: pieces }),
        reason: reason.trim(),
      }),
    onSuccess: () => {
      toast(`Stock for ${sku.name} is now ${n(after)} pieces on hand.`, 'patti')
      setAmount('')
      setReason('')
      qc.invalidateQueries({ queryKey: ['catalogue'] })
      qc.invalidateQueries({ queryKey: ['stock'] })
    },
    onError: (e) => toast(e instanceof Error ? e.message : 'Could not change stock.', 'khata'),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    if (valid) adjust.mutate()
  }

  return (
    <section>
      <h3>Adjust stock</h3>
      <div className="st-adjust">
        {/* Kept outside the form: the shared tab buttons have no type and would submit it. */}
        <Tabs
          value={mode}
          onChange={setMode}
          options={[
            { value: 'delta', label: 'Add or remove' },
            { value: 'set', label: 'Set counted stock' },
          ]}
        />
        <form className="st-adjust-form" onSubmit={submit}>
          <div className="st-adjust-row">
            <Field label={mode === 'set' ? 'Counted on hand' : 'Change'} hint={mode === 'delta' ? 'Use a minus sign to remove, like -12' : undefined}>
              <input
                type="number"
                inputMode="numeric"
                step={unit === 'cases' ? 'any' : 1}
                min={mode === 'set' ? 0 : undefined}
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                required
              />
            </Field>
            <Field label="In">
              <select value={unit} onChange={(e) => setUnit(e.target.value as 'pieces' | 'cases')}>
                <option value="pieces">Pieces</option>
                <option value="cases">Cases of {n(sku.pieces_per_case)}</option>
              </select>
            </Field>
          </div>
          <Field label="Reason" hint="Kept in the audit log. For example: monthly count, damaged in transit, returned by shop.">
            <input value={reason} onChange={(e) => setReason(e.target.value)} minLength={3} maxLength={200} required />
          </Field>
          {amount.trim() !== '' && Number.isFinite(after) && (
            <p className={clsx('small', after < sku.stock.reserved_pieces ? 'st-warn' : 'muted')}>
              On hand goes from {n(sku.stock.on_hand_pieces)} to {n(after)} pieces.
              {after < sku.stock.reserved_pieces && ` That is below the ${n(sku.stock.reserved_pieces)} reserved for approved orders.`}
            </p>
          )}
          <div>
            <Button variant="primary" type="submit" disabled={!valid} busy={adjust.isPending}>
              Save change
            </Button>
          </div>
        </form>
      </div>
    </section>
  )
}

function Together({ skuId, onOpen }: { skuId: string; onOpen: (id: string) => void }) {
  const q = useQuery({
    queryKey: ['insights', 'together', skuId],
    queryFn: () => api.get<{ total: number; items: Together[] }>(`/api/v1/insights/together/${encodeURIComponent(skuId)}`),
  })
  const items = (q.data?.items ?? []).slice(0, 6)
  return (
    <section>
      <h3>Often bought with</h3>
      {q.isError ? (
        <p className="muted small">The purchase graph is not available right now.</p>
      ) : q.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <p className="muted small">No shop has bought this alongside anything else yet.</p>
      ) : (
        <ul className="st-together">
          {items.map((t) => (
            <li key={t.sku_id}>
              <button onClick={() => onOpen(t.sku_id)}>{t.name}</button>
              <span className="small muted">
                {n(t.shops_buying_both)} {t.shops_buying_both === 1 ? 'shop' : 'shops'} buy both, {t.lift.toFixed(1)}× more likely
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

interface StockRow {
  sku_id: string
  name: string
  on_hand_pieces: number
  reserved_pieces: number
  available_pieces: number
}

/** Download every product with less than one case free, for a purchase order or a call. */
function LowStockCsv() {
  const toast = useToast()
  const { shop } = useShop()
  const [busy, setBusy] = useState(false)
  async function save() {
    setBusy(true)
    try {
      const res = await api.get<{ items: StockRow[] }>(`/api/v1/stock${qs({ low_only: true, storefront: shop })}`)
      if (!res.items.length) {
        toast('Nothing is low on stock right now.', 'quiet')
        return
      }
      const today = new Date().toISOString().slice(0, 10)
      saveCsv(
        `low-stock-${today}.csv`,
        ['SKU', 'Product', 'On hand (pcs)', 'Reserved (pcs)', 'Free (pcs)'],
        res.items.map((r) => [r.sku_id, r.name, r.on_hand_pieces, r.reserved_pieces, r.available_pieces]),
      )
      toast(`Saved ${res.items.length} low-stock products as CSV.`, 'patti')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not export low stock', 'khata')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button size="md" variant="quiet" onClick={save} busy={busy}>
      <Download aria-hidden /> Low stock CSV
    </Button>
  )
}
