import clsx from 'clsx'
import { useEffect, useId, useRef, useState } from 'react'
import type { CSSProperties, FormEvent, ReactNode } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Power, PowerOff } from 'lucide-react'
import { ApiError, api } from '../../lib/api'
import { n } from '../../lib/format'
import { useKillSwitch, useMeta } from '../../lib/queries'
import type { PricingPolicy, RulesPolicy } from '../../lib/types'
import { Button, ErrorNote, Loading, PageHeader, Panel, useToast } from '../../components/ui'
import './settings.css'
import { ShopNote } from '../ShopBits'

// Shared helpers ---------------------------------------------------------------------------

type Errors = Record<string, string>

/** Turn a FastAPI 422 body into { "field.path": "message" }. */
function fieldErrors(error: unknown): Errors {
  if (!(error instanceof ApiError) || !Array.isArray(error.detail)) return {}
  const out: Errors = {}
  for (const d of error.detail as { loc?: unknown[]; msg?: string }[]) {
    const key = (d.loc ?? []).filter((x) => x !== 'body').join('.')
    if (key && d.msg && !out[key]) out[key] = d.msg.replace(/^Input should be/, 'Should be')
  }
  return out
}

function FieldError({ id, text }: { id: string; text?: string }) {
  if (!text) return null
  return (
    <span className="set-error" id={id} role="alert">
      {text}
    </span>
  )
}

/** Rupees from paise, with paise shown only when there are some. */
function inr(paise: number): string {
  const r = paise / 100
  return `₹${Number.isInteger(r) ? n(r) : r.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function wholeIn(text: string, min: number, max: number): number | null {
  if (!/^\d+$/.test(text.trim())) return null
  const v = Number(text)
  return v >= min && v <= max ? v : null
}

// Price ruler ------------------------------------------------------------------------------

// An example line: list price ₹100, MRP ₹110 and a floor of ₹95. Real floors are per product,
// come from landed cost plus minimum margin, and never leave the price engine.
const LIST = 10_000
const FLOOR = 9_500
const MRP = 11_000
const LO = 8_800
const HI = 11_300
const BP_MAX = 10_000
const SLIDER_MAX = 1_000

const at = (paise: number) => ((paise - LO) / (HI - LO)) * 100
/** The slider runs on a square-root scale so the useful 0–6% range gets most of the travel. */
const bpToSlider = (bp: number) => Math.round(Math.sqrt(Math.min(Math.max(bp, 0), BP_MAX) / BP_MAX) * SLIDER_MAX)
const sliderToBp = (pos: number) => Math.round((pos / SLIDER_MAX) ** 2 * BP_MAX)
const ceilDiv = (a: number, b: number) => Math.ceil(a / b)

function bands(bp: number) {
  const edge = ceilDiv(LIST * (BP_MAX - bp), BP_MAX)
  const agent = bp > 0 && edge >= FLOOR && edge < LIST
  return { edge, agent }
}

type Verdict = { band: 'auto' | 'agent' | 'owner' | 'reject'; title: string; text: string }

function verdict(ask: number, bp: number): Verdict {
  const { edge, agent } = bands(bp)
  if (ask > MRP)
    return { band: 'reject', title: 'Refused', text: `Above MRP. Nothing is sold above ${inr(MRP)}; the desk repeats ${inr(LIST)}.` }
  if (ask >= LIST) return { band: 'auto', title: 'Accepted', text: `Booked at ${inr(LIST)}. The desk never charges more than list, even if the shop offers it.` }
  if (ask < FLOOR)
    return { band: 'reject', title: 'Refused', text: `Below your floor. The desk declines politely and repeats ${inr(LIST)}. The floor is never mentioned.` }
  if (agent && ask >= edge) {
    const rounded = Math.ceil(edge / 100) * 100
    const holding = rounded < LIST ? rounded : edge
    return {
      band: 'agent',
      title: 'Desk counters',
      text: `The desk offers ${inr(Math.max(ask, holding))} on its own, asking for something in return such as UPI on delivery.`,
    }
  }
  const upper = agent ? edge : LIST
  const mid = Math.min(Math.max(Math.round((ask + upper) / 200) * 100, ask), upper)
  return {
    band: 'owner',
    title: 'Comes to you',
    text: `You get a one-tap card, with a suggestion of ${inr(mid)}. The shop hears back once you decide.`,
  }
}

function PriceRuler({ bp }: { bp: number }) {
  const [ask, setAsk] = useState(9_700)
  const { edge, agent } = bands(bp)
  const ownerTop = agent ? edge : LIST
  const v = verdict(ask, bp)
  const askId = useId()
  const span = (a: number, b: number): CSSProperties => ({ left: `${at(a)}%`, width: `${Math.max(0, at(b) - at(a))}%` })
  const ticks = Array.from({ length: (HI - LO) / 100 + 1 }, (_, i) => LO + i * 100)

  return (
    <div className="ruler-wrap">
      <div className="ruler" aria-hidden>
        <div className="ruler-top">
          <span className="ruler-pin" style={{ left: `${at(LIST)}%` }}>
            List {inr(LIST)}
          </span>
          <span className="ruler-pin is-mrp" style={{ left: `${at(MRP)}%` }}>
            MRP {inr(MRP)}
          </span>
        </div>
        <div className="ruler-strip">
          <span className="pband pband-reject" style={span(LO, FLOOR)} />
          <span className="pband pband-owner" style={span(FLOOR, ownerTop)}>
            <em>You</em>
          </span>
          <span className={clsx('pband pband-agent', !agent && 'is-gone')} style={agent ? span(edge, LIST) : span(LIST, LIST)} />
          <span className="pband pband-auto" style={span(LIST, MRP)}>
            <em>Accept</em>
          </span>
          <span className="pband pband-reject" style={span(MRP, HI)} />
          <span className="ruler-line" style={{ left: `${at(FLOOR)}%` }} />
          <span className="ruler-line is-list" style={{ left: `${at(LIST)}%` }} />
          <span className="ruler-line" style={{ left: `${at(MRP)}%` }} />
          <span className={clsx('ruler-ask', `is-${v.band}`)} style={{ left: `${at(ask)}%` }} />
        </div>
        <div className="ruler-scale">
          {ticks.map((t) => (
            <span key={t} className={clsx('rtick', t % 500 === 0 && 'is-major')} style={{ left: `${at(t)}%` }}>
              {t % 500 === 0 && <b>{t / 100}</b>}
            </span>
          ))}
        </div>
        <div className="ruler-bottom">
          <span className="ruler-pin is-floor" style={{ left: `${at(FLOOR)}%` }}>
            Floor {inr(FLOOR)}
          </span>
        </div>
        <div className="ruler-bottom">
          <span className={clsx('ruler-pin is-edge', !agent && 'is-gone')} style={{ left: `${at(agent ? edge : LIST)}%` }}>
            Desk goes down to {inr(edge)}
          </span>
        </div>
      </div>

      <div className="ruler-try">
        <label htmlFor={askId} className="field-label">
          Try a shop’s ask
        </label>
        <div className="ruler-try-row">
          <input
            id={askId}
            type="range"
            min={LO}
            max={HI}
            step={50}
            value={ask}
            onChange={(e) => setAsk(Number(e.target.value))}
            aria-valuetext={`Shop asks ${inr(ask)}: ${v.title}`}
          />
          <output htmlFor={askId} className="figure-sm">
            {inr(ask)}
          </output>
        </div>
        <p className={clsx('ruler-verdict', `is-${v.band}`)} aria-live="polite">
          <strong>{v.title}.</strong> {v.text}
        </p>
      </div>

      <ul className="ruler-key">
        <li>
          <i className="rsw rsw-auto" />
          <span>
            <b>{inr(LIST)} to {inr(MRP)}</b> Accepted at list.
          </span>
        </li>
        <li className={clsx(!agent && 'is-off')}>
          <i className="rsw rsw-agent" />
          <span>
            {agent ? (
              <>
                <b>
                  {inr(edge)} to just under {inr(LIST)}
                </b>{' '}
                The desk counters on its own, at no less than {inr(edge)}, and asks for something in return.
              </>
            ) : bp === 0 ? (
              <>
                <b>No desk band</b> The desk never concedes on its own. Every ask below list comes to you.
              </>
            ) : (
              <>
                <b>No desk band on this product</b> {inr(edge)} would be under the floor, so the desk will not concede
                here. Products with more margin still get the band.
              </>
            )}
          </span>
        </li>
        <li>
          <i className="rsw rsw-owner" />
          <span>
            <b>
              {inr(FLOOR)} to just under {inr(ownerTop)}
            </b>{' '}
            You decide with one tap.
          </span>
        </li>
        <li>
          <i className="rsw rsw-reject" />
          <span>
            <b>
              Under {inr(FLOOR)} or over {inr(MRP)}
            </b>{' '}
            Refused politely.
          </span>
        </li>
      </ul>
    </div>
  )
}

// Pricing ----------------------------------------------------------------------------------

const TIER_LABEL: Record<string, string> = {
  retailer: 'Kirana shops',
  wholesaler: 'Wholesalers',
  modern_trade: 'Modern trade',
}

type PricingDraft = { bp: string; rounds: string; hours: string; mov: Record<string, string> }

function pricingDraft(p: PricingPolicy): PricingDraft {
  return {
    bp: String(p.agent_band_bp),
    rounds: String(p.max_negotiation_rounds),
    hours: String(p.offer_validity_hours),
    mov: Object.fromEntries(Object.entries(p.mov_by_tier).map(([k, m]) => [k, m.paise == null ? '' : String(m.paise / 100)])),
  }
}

function PricingSection() {
  const qc = useQueryClient()
  const toast = useToast()
  const query = useQuery({
    queryKey: ['settings', 'pricing'],
    queryFn: () => api.get<PricingPolicy>('/api/v1/settings/pricing-policy'),
  })
  const [draft, setDraft] = useState<PricingDraft | null>(null)
  const [errors, setErrors] = useState<Errors>({})
  const save = useMutation({
    mutationFn: (body: unknown) => api.put<PricingPolicy>('/api/v1/settings/pricing-policy', body),
    onSuccess: (data) => {
      qc.setQueryData(['settings', 'pricing'], data)
      setDraft(null)
      setErrors({})
      toast('Pricing saved', 'patti')
    },
    onError: (e) => {
      const fe = fieldErrors(e)
      setErrors(fe)
      toast(Object.keys(fe).length ? 'Some values need fixing' : e instanceof Error ? e.message : 'Could not save', 'khata')
    },
  })
  const uid = useId()

  if (query.isLoading) return <Loading label="Loading pricing" />
  if (query.error || !query.data) return <ErrorNote error={query.error} retry={() => query.refetch()} />

  const base = pricingDraft(query.data)
  const form = draft ?? base
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(base)
  const bp = Math.min(BP_MAX, Math.max(0, Math.round(Number(form.bp) || 0)))

  function set(patch: Partial<PricingDraft>, clear: string[]) {
    setDraft({ ...form, ...patch })
    if (clear.some((k) => errors[k])) {
      const next = { ...errors }
      clear.forEach((k) => delete next[k])
      setErrors(next)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: Errors = {}
    const band = wholeIn(form.bp, 0, BP_MAX)
    if (band === null) errs.agent_band_bp = `A whole number from 0 to ${n(BP_MAX)}`
    const rounds = wholeIn(form.rounds, 0, 20)
    if (rounds === null) errs.max_negotiation_rounds = 'A whole number from 0 to 20'
    const hours = wholeIn(form.hours, 1, 720)
    if (hours === null) errs.offer_validity_hours = 'A whole number of hours from 1 to 720'
    const mov: Record<string, number> = {}
    for (const [tier, text] of Object.entries(form.mov)) {
      const r = Number(text)
      if (text.trim() === '' || !Number.isFinite(r) || r < 0 || r > 1_000_000_000 || !/^\d+(\.\d{1,2})?$/.test(text.trim()))
        errs[`mov_paise_by_tier.${tier}`] = 'Rupees, up to two decimals'
      else mov[tier] = Math.round(r * 100)
    }
    setErrors(errs)
    if (Object.keys(errs).length) return
    save.mutate({
      agent_band_bp: band,
      max_negotiation_rounds: rounds,
      offer_validity_hours: hours,
      mov_paise_by_tier: mov,
    })
  }

  const pct = bp / 100
  return (
    <form onSubmit={submit} noValidate className="set-form">
      <div className="band-control">
        <div className="band-readout">
          <span className="field-label" id={`${uid}-bp-label`}>
            How far the desk may come down on its own
          </span>
          <span className="figure">{pct.toLocaleString('en-IN', { maximumFractionDigits: 2 })}%</span>
          <span className="small muted">below the shop’s price, {n(bp)} basis points</span>
        </div>
        <input
          type="range"
          className="band-slider"
          min={0}
          max={SLIDER_MAX}
          value={bpToSlider(bp)}
          onChange={(e) => set({ bp: String(sliderToBp(Number(e.target.value))) }, ['agent_band_bp'])}
          aria-labelledby={`${uid}-bp-label`}
          aria-valuetext={`${pct}% (${bp} basis points)`}
          aria-describedby={errors.agent_band_bp ? `${uid}-bp-err` : undefined}
        />
        <label className="band-exact">
          <span className="small muted">Exact, in basis points (100 = 1%)</span>
          <input
            className="input"
            inputMode="numeric"
            value={form.bp}
            onChange={(e) => set({ bp: e.target.value }, ['agent_band_bp'])}
            aria-invalid={!!errors.agent_band_bp}
            aria-describedby={errors.agent_band_bp ? `${uid}-bp-err` : undefined}
          />
        </label>
        <FieldError id={`${uid}-bp-err`} text={errors.agent_band_bp} />
      </div>

      <PriceRuler bp={bp} />

      <div className="set-grid">
        <label className="field">
          <span className="field-label">Haggling rounds before the desk stops</span>
          <input
            inputMode="numeric"
            value={form.rounds}
            onChange={(e) => set({ rounds: e.target.value }, ['max_negotiation_rounds'])}
            aria-invalid={!!errors.max_negotiation_rounds}
            aria-describedby={`${uid}-rounds-hint`}
          />
          <span className="field-hint" id={`${uid}-rounds-hint`}>
            After this many asks on one order the desk gives the same answer every time, so a shop cannot keep probing.
            0 to 20.
          </span>
          <FieldError id={`${uid}-rounds-err`} text={errors.max_negotiation_rounds} />
        </label>
        <label className="field">
          <span className="field-label">Hours a price offer stays good</span>
          <input
            inputMode="numeric"
            value={form.hours}
            onChange={(e) => set({ hours: e.target.value }, ['offer_validity_hours'])}
            aria-invalid={!!errors.offer_validity_hours}
            aria-describedby={`${uid}-hours-hint`}
          />
          <span className="field-hint" id={`${uid}-hours-hint`}>
            Every price the desk commits to is a signed offer that expires. 1 to 720 hours.
          </span>
          <FieldError id={`${uid}-hours-err`} text={errors.offer_validity_hours} />
        </label>
      </div>

      <fieldset className="set-fieldset">
        <legend>Smallest order you will deliver</legend>
        <p className="field-hint">Orders under this value are flagged before they reach you.</p>
        <div className="set-grid set-grid-3">
          {Object.keys(form.mov).map((tier) => {
            const key = `mov_paise_by_tier.${tier}`
            return (
              <label className="field" key={tier}>
                <span className="field-label">{TIER_LABEL[tier] ?? tier}</span>
                <span className="rupee-input">
                  <i aria-hidden>₹</i>
                  <input
                    inputMode="decimal"
                    value={form.mov[tier]}
                    onChange={(e) => set({ mov: { ...form.mov, [tier]: e.target.value } }, [key])}
                    aria-invalid={!!errors[key]}
                  />
                </span>
                <FieldError id={`${uid}-${tier}-err`} text={errors[key]} />
              </label>
            )
          })}
        </div>
      </fieldset>

      <SaveBar dirty={dirty} busy={save.isPending} label="Save pricing" onReset={() => (setDraft(null), setErrors({}))} />
    </form>
  )
}

function SaveBar({ dirty, busy, label, onReset }: { dirty: boolean; busy: boolean; label: string; onReset: () => void }) {
  return (
    <div className={clsx('save-bar', dirty && 'is-dirty')}>
      <span className="small">{dirty ? 'You have unsaved changes.' : 'Saved values are in use.'}</span>
      <div className="save-bar-btns">
        {dirty && (
          <Button type="button" variant="quiet" size="sm" onClick={onReset}>
            Undo changes
          </Button>
        )}
        <Button type="submit" variant="primary" disabled={!dirty} busy={busy}>
          {label}
        </Button>
      </div>
    </div>
  )
}

// Order rules ------------------------------------------------------------------------------

type RuleSpec = {
  key: string
  label: string
  hint: ReactNode
  kind: 'bool' | 'int' | 'float' | 'percent'
  min?: number
  max?: number
  /** The minimum itself is not allowed (pydantic gt). */
  above?: boolean
  suffix?: string
}

const RULES: { title: string; items: RuleSpec[] }[] = [
  {
    title: 'Unusual quantities',
    items: [
      {
        key: 'anomaly_max_multiplier',
        label: 'Ask when a quantity is this many times their biggest order',
        hint: 'Compared with the most this shop has ever bought of that item. Above it, the shop is asked to confirm.',
        kind: 'float',
        min: 1,
        above: true,
        max: 100,
        suffix: 'times',
      },
      {
        key: 'anomaly_median_multiplier',
        label: 'Ask when a quantity is this many times their usual order',
        hint: 'Compared with what the shop normally buys of that item.',
        kind: 'float',
        min: 1,
        above: true,
        max: 100,
        suffix: 'times',
      },
      {
        key: 'anomaly_min_times_ordered',
        label: 'Past orders needed before these checks start',
        hint: 'A shop’s history counts only once it has bought the item this many times.',
        kind: 'int',
        min: 1,
        max: 1000,
        suffix: 'orders',
      },
    ],
  },
  {
    title: 'Credit',
    items: [
      {
        key: 'overdue_grace_days',
        label: 'Hold orders when a bill is this many days overdue',
        hint: 'Counted from the due date, which already includes the shop’s credit days.',
        kind: 'int',
        min: 0,
        max: 365,
        suffix: 'days',
      },
    ],
  },
  {
    title: 'Stock and repeat orders',
    items: [
      {
        key: 'part_fill_whole_units',
        label: 'Part-fill in whole units only',
        hint: 'When stock is short, send 4 peti rather than 4 peti and 7 pieces. If not even one unit is left, the line is out of stock.',
        kind: 'bool',
      },
      {
        key: 'ask_on_forwarded',
        label: 'Ask before booking a forwarded order',
        hint: 'A forwarded message may be an old order. The shop is asked whether it is a new one.',
        kind: 'bool',
      },
    ],
  },
  {
    title: 'Questions to the shop',
    items: [
      {
        key: 'max_clarification_options',
        label: 'Choices offered when a product is unclear',
        hint: 'WhatsApp allows at most three reply buttons.',
        kind: 'int',
        min: 1,
        max: 3,
      },
      {
        key: 'min_option_share',
        label: 'Leave out choices less likely than',
        hint: 'A product the matcher gives less than this share is noise, not a real choice.',
        kind: 'percent',
        min: 0,
        max: 100,
        suffix: '%',
      },
      {
        key: 'button_label_max_chars',
        label: 'Longest button label',
        hint: 'WhatsApp cuts reply-button titles at 20 characters.',
        kind: 'int',
        min: 4,
        max: 20,
        suffix: 'letters',
      },
    ],
  },
]
const SPECS = RULES.flatMap((g) => g.items)

type RulesDraft = Record<string, string | boolean>

function rulesDraft(p: RulesPolicy): RulesDraft {
  const out: RulesDraft = {}
  for (const s of SPECS) {
    const v = p[s.key]
    if (v === undefined) continue
    if (s.kind === 'bool') out[s.key] = Boolean(v)
    else if (s.kind === 'percent') out[s.key] = String(Number(((v as number) * 100).toFixed(4)))
    else out[s.key] = String(v)
  }
  return out
}

function rangeText(s: RuleSpec): string {
  const lo = s.above ? `more than ${s.min}` : `${s.min}`
  return `${lo} to ${s.max}`
}

function Switch({
  checked,
  onChange,
  label,
  describedBy,
}: {
  checked: boolean
  onChange: (v: boolean) => void
  label: string
  describedBy?: string
}) {
  return (
    <span className="set-switch">
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        aria-label={label}
        aria-describedby={describedBy}
      />
      <span className="set-switch-track" aria-hidden>
        <span className="set-switch-knob" />
      </span>
    </span>
  )
}

function RulesSection() {
  const qc = useQueryClient()
  const toast = useToast()
  const query = useQuery({
    queryKey: ['settings', 'rules'],
    queryFn: () => api.get<RulesPolicy>('/api/v1/settings/rules-policy'),
  })
  const [draft, setDraft] = useState<RulesDraft | null>(null)
  const [errors, setErrors] = useState<Errors>({})
  const save = useMutation({
    mutationFn: (body: unknown) => api.put<RulesPolicy>('/api/v1/settings/rules-policy', body),
    onSuccess: (data) => {
      qc.setQueryData(['settings', 'rules'], data)
      setDraft(null)
      setErrors({})
      toast('Order rules saved', 'patti')
    },
    onError: (e) => {
      const fe = fieldErrors(e)
      setErrors(fe)
      toast(Object.keys(fe).length ? 'Some values need fixing' : e instanceof Error ? e.message : 'Could not save', 'khata')
    },
  })
  const uid = useId()

  if (query.isLoading) return <Loading label="Loading order rules" />
  if (query.error || !query.data) return <ErrorNote error={query.error} retry={() => query.refetch()} />

  const base = rulesDraft(query.data)
  const form = draft ?? base
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(base)

  function set(key: string, value: string | boolean) {
    setDraft({ ...form, [key]: value })
    if (errors[key]) {
      const next = { ...errors }
      delete next[key]
      setErrors(next)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: Errors = {}
    const body: Record<string, number | boolean> = {}
    for (const s of SPECS) {
      const raw = form[s.key]
      if (raw === undefined) continue
      if (s.kind === 'bool') {
        body[s.key] = Boolean(raw)
        continue
      }
      const text = String(raw).trim()
      const v = Number(text)
      const okShape = s.kind === 'int' ? /^\d+$/.test(text) : /^\d+(\.\d+)?$/.test(text)
      const lo = s.min ?? -Infinity
      const hi = s.max ?? Infinity
      if (!okShape || !Number.isFinite(v) || (s.above ? v <= lo : v < lo) || v > hi) {
        errs[s.key] = `${s.kind === 'int' ? 'A whole number' : 'A number'}, ${rangeText(s)}`
        continue
      }
      body[s.key] = s.kind === 'percent' ? Number((v / 100).toFixed(6)) : v
    }
    setErrors(errs)
    if (Object.keys(errs).length) return
    save.mutate(body)
  }

  return (
    <form onSubmit={submit} noValidate className="set-form">
      {RULES.map((group) => (
        <fieldset className="set-fieldset set-rules-group" key={group.title}>
          <legend>{group.title}</legend>
          <div className="set-rules-list">
            {group.items
              .filter((s) => form[s.key] !== undefined)
              .map((s) => {
                const hintId = `${uid}-${s.key}-hint`
                const errId = `${uid}-${s.key}-err`
                if (s.kind === 'bool') {
                  return (
                    <div className="set-rule set-rule-bool" key={s.key}>
                      <div>
                        <span className="set-rule-label">{s.label}</span>
                        <span className="field-hint" id={hintId}>
                          {s.hint}
                        </span>
                        <FieldError id={errId} text={errors[s.key]} />
                      </div>
                      <Switch
                        checked={Boolean(form[s.key])}
                        onChange={(v) => set(s.key, v)}
                        label={s.label}
                        describedBy={hintId}
                      />
                    </div>
                  )
                }
                return (
                  <label className="set-rule" key={s.key}>
                    <div>
                      <span className="set-rule-label">{s.label}</span>
                      <span className="field-hint" id={hintId}>
                        {s.hint} Allowed: {rangeText(s)}.
                      </span>
                      <FieldError id={errId} text={errors[s.key]} />
                    </div>
                    <span className="set-rule-input">
                      <input
                        className="input"
                        inputMode={s.kind === 'int' ? 'numeric' : 'decimal'}
                        value={String(form[s.key])}
                        onChange={(e) => set(s.key, e.target.value)}
                        aria-invalid={!!errors[s.key]}
                        aria-describedby={errors[s.key] ? `${hintId} ${errId}` : hintId}
                      />
                      {s.suffix && <span className="set-rule-suffix">{s.suffix}</span>}
                    </span>
                  </label>
                )
              })}
          </div>
        </fieldset>
      ))}
      <SaveBar dirty={dirty} busy={save.isPending} label="Save order rules" onReset={() => (setDraft(null), setErrors({}))} />
    </form>
  )
}

// Kill switch ------------------------------------------------------------------------------

function KillSection() {
  const meta = useMeta()
  const kill = useKillSwitch()
  const qc = useQueryClient()
  const toast = useToast()
  const [confirming, setConfirming] = useState(false)
  const confirmRef = useRef<HTMLDivElement>(null)
  const on = meta.data?.kill_switch ?? false

  useEffect(() => {
    if (confirming) confirmRef.current?.querySelector<HTMLButtonElement>('.kill-go')?.focus()
  }, [confirming])

  async function flip(next: boolean) {
    try {
      await kill.mutateAsync(next)
      qc.invalidateQueries({ queryKey: ['ops'] })
      setConfirming(false)
      toast(next ? 'Replies paused. Nothing goes to shops until you resume.' : 'Replies resumed.', next ? 'khata' : 'patti')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not change the switch', 'khata')
    }
  }

  return (
    <section className={clsx('kill-panel', on && 'is-on')} aria-labelledby="kill-title">
      <div className="kill-panel-state">
        {on ? <PowerOff aria-hidden /> : <Power aria-hidden />}
        <div>
          <h2 id="kill-title">{on ? 'Replies are paused' : 'Replies are on'}</h2>
          <p>{on ? 'No shop is hearing from ThokDesk right now.' : 'Shops get read-backs, questions and prices as normal.'}</p>
        </div>
      </div>

      <div className="kill-panel-body">
        <p className="kill-lead">The kill switch stops every message to every shop at once. Use it if something looks wrong.</p>
        <ul className="kill-facts">
          <li>No read-backs, questions or price counters go out while it is on.</li>
          <li>Orders keep arriving and wait for you here. You can still approve them.</li>
          <li>Your own notes from ThokDesk keep coming to you.</li>
          <li>
            From your WhatsApp, <q className="serif">bot band</q> pauses and <q className="serif">bot chalu</q> resumes.
          </li>
        </ul>

        {meta.isLoading ? (
          <Loading />
        ) : on ? (
          <Button variant="primary" size="lg" onClick={() => flip(false)} busy={kill.isPending}>
            Resume replies
          </Button>
        ) : confirming ? (
          <div className="kill-confirm" role="group" aria-labelledby="kill-confirm-q">
            <p id="kill-confirm-q">
              <strong>Pause replies to every shop?</strong> Shops waiting on an answer will not get one until you resume.
            </p>
            <div className="kill-confirm-btns" ref={confirmRef}>
              <Button variant="danger" size="lg" className="kill-go" onClick={() => flip(true)} busy={kill.isPending}>
                Yes, pause replies
              </Button>
              <Button variant="quiet" size="lg" onClick={() => setConfirming(false)}>
                Keep replies on
              </Button>
            </div>
          </div>
        ) : (
          <Button variant="danger" size="lg" onClick={() => setConfirming(true)}>
            Pause all replies
          </Button>
        )}
      </div>
    </section>
  )
}

// Page -------------------------------------------------------------------------------------

export default function Settings() {
  return (
    <>
      <ShopNote />
      <PageHeader
        title="Settings"
        lead="How far the desk may bargain on its own, when it stops to ask the shop, and the switch that pauses every reply."
      >
        <nav className="set-nav" aria-label="Settings sections">
          <a href="#prices">Price bands</a>
          <a href="#rules">Order rules</a>
          <a href="#kill">Kill switch</a>
        </nav>
      </PageHeader>

      <div className="settings">
        <div id="prices" className="set-anchor">
          <Panel
            title="Price bands"
            aside={<span className="small muted">Shown on an example item</span>}
            className="set-panel"
          >
            <p className="set-intro">
              When a shop haggles, a fixed price engine answers, never the language model. It sorts each ask into a band
              you control. The ruler shows an item with a list price of ₹100.
            </p>
            <PricingSection />
          </Panel>
        </div>

        <div id="rules" className="set-anchor">
          <Panel title="Order rules" className="set-panel">
            <p className="set-intro">When the desk stops to ask the shop, and when it holds an order for you.</p>
            <RulesSection />
          </Panel>
        </div>

        <div id="kill" className="set-anchor">
          <KillSection />
        </div>
      </div>
    </>
  )
}
