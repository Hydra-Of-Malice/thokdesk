import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qs } from '../../lib/api'
import type { Money as MoneyValue } from '../../lib/types'
import type { Tone } from '../../lib/format'
import { day, n, rupees, when } from '../../lib/format'
import { Button, Empty, ErrorNote, Loading, Panel, Tag, useToast } from '../../components/ui'

type Tier = 'gentle' | 'firm' | 'owner_call'
type Skip = 'kill_switch_on' | 'blocked_shop' | 'unknown_shop' | 'payment_claim_pending' | 'cooldown' | 'nothing_overdue'

interface Candidate {
  customer_id: string
  shop_name: string
  contact_name: string | null
  language: string
  tier: Tier
  overdue: MoneyValue
  outstanding: MoneyValue
  overdue_invoices: number
  oldest_due_on: string
  days_overdue: number
  last_followup_at: string | null
  eligible: boolean
  skip_reasons: Skip[]
  why: string[]
  action: 'message' | 'call'
  text: string | null
  call_note: string | null
}

interface FollowupEvent {
  seq?: number
  event?: string
  status?: 'sent' | 'call_task' | 'blocked'
  customer_id: string
  shop_name?: string
  tier?: Tier
  overdue: MoneyValue
  days_overdue?: number
  at: string
  actor?: string
  reasons?: string[]
  text?: string
}

interface Preview {
  as_of: string
  kill_switch: boolean
  policy: { cooldown_days: number; gentle_max_days: number; firm_max_days: number; upi_id: string | null; auto: boolean }
  items: Candidate[]
  call_tasks: FollowupEvent[]
}

interface SendResult {
  sent: number
  call_task: number
  blocked: number
  results: FollowupEvent[]
}

const PATH = '/api/v1/followups/payment-reminders'

const TIER: Record<Tier, { label: string; tone: Tone }> = {
  gentle: { label: 'Gentle', tone: 'quiet' },
  firm: { label: 'Firm', tone: 'haldi' },
  owner_call: { label: 'Call them', tone: 'khata' },
}

const SKIP: Record<string, string> = {
  kill_switch_on: 'Kill switch is on',
  blocked_shop: 'Shop is blocked',
  unknown_shop: 'Not a registered shop',
  payment_claim_pending: 'Says it has paid',
  cooldown: 'Followed up recently',
  nothing_overdue: 'Nothing overdue',
  kill_switch: 'Kill switch is on',
  commitment_blocked: 'Stopped by the checker',
  guard_blocked: 'Stopped by the guard',
  no_approval_record: 'Promise without approval',
}

const EVENT: Record<string, { label: string; tone: Tone }> = {
  payment_reminder_sent: { label: 'Reminder sent', tone: 'patti' },
  payment_reminder_owner_call: { label: 'Call task', tone: 'haldi' },
  payment_reminder_blocked: { label: 'Not sent', tone: 'khata' },
}

const LANGUAGE: Record<string, string> = { hi: 'Hindi', 'hi-Latn': 'Hinglish', en: 'English' }

function skipLabel(code: string): string {
  return SKIP[code] ?? code.replace(/_/g, ' ')
}

function summary(r: SendResult): string {
  const parts = []
  if (r.sent) parts.push(`${r.sent} reminder${r.sent === 1 ? '' : 's'} sent`)
  if (r.call_task) parts.push(`${r.call_task} call task${r.call_task === 1 ? '' : 's'} added`)
  if (r.blocked) parts.push(`${r.blocked} not sent`)
  return parts.length ? `${parts.join(', ')}.` : 'Nothing to send right now.'
}

export function PaymentFollowups() {
  const qc = useQueryClient()
  const toast = useToast()
  const preview = useQuery({ queryKey: ['followups'], queryFn: () => api.get<Preview>(PATH) })
  const [busy, setBusy] = useState<string | null>(null)
  const send = useMutation({
    mutationFn: (body: { customer_ids: string[] } | { all: true }) => api.post<SendResult>(`${PATH}/send`, body),
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ['followups'] })
      const blocked = r.results.find((x) => x.status === 'blocked')
      const why = blocked?.reasons?.length ? ` (${blocked.reasons.map(skipLabel).join(', ')})` : ''
      toast(`${summary(r)}${r.blocked ? why : ''}`, r.blocked && !r.sent && !r.call_task ? 'khata' : 'patti')
    },
    onError: (err) => toast(`Not sent: ${err instanceof Error ? err.message : 'the server did not answer'}.`, 'khata'),
    onSettled: () => setBusy(null),
  })
  const go = (key: string, body: { customer_ids: string[] } | { all: true }) => {
    setBusy(key)
    send.mutate(body)
  }

  if (preview.isPending) return <Loading label="Loading payment follow-ups" />
  if (preview.isError) return <ErrorNote error={preview.error} retry={() => preview.refetch()} />
  const { items, policy, kill_switch: killed, call_tasks: tasks } = preview.data
  const messages = items.filter((c) => c.action === 'message')
  const calls = items.filter((c) => c.action === 'call')
  const ready = items.filter((c) => c.eligible).length

  return (
    <div className="stack">
      <Panel
        title="Payment follow-ups"
        aside={
          <Button variant="primary" size="sm" disabled={ready === 0 || killed} busy={busy === 'all'} onClick={() => go('all', { all: true })}>
            Follow up all ready ({n(ready)})
          </Button>
        }
      >
        <p className="small muted fu-lead">
          Shops with bills past their due date. Up to {policy.gentle_max_days} days late gets a gentle reminder, up to{' '}
          {policy.firm_max_days} days a firm one, older than that is a call for you; the shop gets no message. Each shop is
          followed up at most once every {n(policy.cooldown_days)} days, in its own language, with the amount from your
          ledger. {policy.upi_id ? <>Reminders include your UPI id {policy.upi_id}.</> : 'Set PAYMENT_REMINDER_UPI_ID to add a UPI line.'}{' '}
          {policy.auto ? 'They also go out on their own once a day.' : 'Nothing goes out until you press Send.'}
        </p>
        {killed && (
          <p className="form-problem" role="status">
            The kill switch is on: no reminder reaches a shop until you turn it off. Call tasks still work.
          </p>
        )}
      </Panel>

      <section aria-labelledby="fu-messages">
        <h2 id="fu-messages" className="money-h2">
          Reminders to shops {messages.length > 0 && <span className="muted">{messages.length}</span>}
        </h2>
        {messages.length === 0 ? (
          <Panel>
            <Empty title="No shop needs a reminder">
              Shops {policy.firm_max_days} days late or less appear here with the message they would get.
            </Empty>
          </Panel>
        ) : (
          <div className="money-claims">
            {messages.map((c) => (
              <ReminderCard key={c.customer_id} c={c} busy={busy === c.customer_id} onSend={() => go(c.customer_id, { customer_ids: [c.customer_id] })} />
            ))}
          </div>
        )}
      </section>

      <Panel flush title={`Calls for you${calls.length ? ` (${calls.length})` : ''}`}>
        {calls.length === 0 ? (
          <div className="money-pad">
            <p className="muted small">No shop is more than {policy.firm_max_days} days late.</p>
          </div>
        ) : (
          <div className="table-wrap">
            <table className="table money-table">
              <thead>
                <tr>
                  <th>Shop</th>
                  <th className="right">Overdue</th>
                  <th>Late since</th>
                  <th>Last follow-up</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {calls.map((c) => (
                  <tr key={c.customer_id}>
                    <td>
                      <Link to={`/console/shops/${c.customer_id}`}>{c.shop_name}</Link>
                      {c.contact_name && <div className="small muted">{c.contact_name}</div>}
                    </td>
                    <td className="right">
                      <strong className="money-amt fu-late">{c.overdue.display}</strong>
                    </td>
                    <td>
                      {day(c.oldest_due_on)}
                      <div className="money-late">{c.days_overdue} days overdue</div>
                    </td>
                    <td>{c.last_followup_at ? when(c.last_followup_at) : <span className="muted">Never</span>}</td>
                    <td className="fu-act">
                      {c.eligible ? (
                        <Button size="sm" busy={busy === c.customer_id} onClick={() => go(c.customer_id, { customer_ids: [c.customer_id] })}>
                          Add to my calls
                        </Button>
                      ) : (
                        <span className="small muted">{c.skip_reasons.map(skipLabel).join(', ')}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {tasks.length > 0 && (
          <div className="money-pad fu-tasks">
            <h3 className="small">Your open call tasks</h3>
            <ul>
              {tasks.map((t) => (
                <li key={t.seq ?? t.customer_id}>
                  <Link to={`/console/shops/${t.customer_id}`}>{t.shop_name ?? t.customer_id}</Link>{' '}
                  <span className="muted small">
                    {t.overdue.display}, {t.days_overdue} days late. Added {when(t.at)}.
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Panel>

      <History />
    </div>
  )
}

function ReminderCard({ c, busy, onSend }: { c: Candidate; busy: boolean; onSend: () => void }) {
  const tier = TIER[c.tier]
  return (
    <article className="slip money-claim">
      <div className="money-claim-head">
        <Link to={`/console/shops/${c.customer_id}`}>{c.shop_name}</Link>
        <span className="fu-tags">
          <Tag tone={tier.tone}>{tier.label}</Tag>
          <Tag>{LANGUAGE[c.language] ?? c.language}</Tag>
        </span>
      </div>
      <p className="small">
        <strong className="money-amt fu-late">{c.overdue.display}</strong> overdue on {n(c.overdue_invoices)}{' '}
        {c.overdue_invoices === 1 ? 'bill' : 'bills'}, oldest due {day(c.oldest_due_on)} ({c.days_overdue} days ago).
        {c.last_followup_at && <span className="muted"> Last followed up {when(c.last_followup_at)}.</span>}
      </p>
      {c.text && <blockquote className="money-claim-text">{c.text}</blockquote>}
      {c.skip_reasons.length > 0 ? (
        <p className="fu-tags">
          {c.skip_reasons.map((s) => (
            <Tag key={s} tone={s === 'cooldown' ? 'quiet' : s === 'payment_claim_pending' ? 'haldi' : 'khata'}>
              {skipLabel(s)}
            </Tag>
          ))}
        </p>
      ) : null}
      <div className="money-claim-actions">
        <Button variant="primary" size="sm" disabled={!c.eligible} busy={busy} onClick={onSend}>
          Send reminder
        </Button>
      </div>
    </article>
  )
}

function History() {
  const history = useQuery({
    queryKey: ['followups', 'history'],
    queryFn: () => api.get<{ items: FollowupEvent[] }>(`${PATH}/history${qs({ limit: 20 })}`),
  })
  if (history.isPending) return <Loading label="Loading follow-up history" />
  if (history.isError) return <ErrorNote error={history.error} retry={() => history.refetch()} />
  if (history.data.items.length === 0) return null
  return (
    <Panel flush title="Recent follow-ups">
      <div className="table-wrap">
        <table className="table money-table">
          <thead>
            <tr>
              <th>When</th>
              <th>Shop</th>
              <th>Outcome</th>
              <th className="right">Overdue</th>
              <th>By</th>
            </tr>
          </thead>
          <tbody>
            {history.data.items.map((e) => {
              const kind = EVENT[e.event ?? ''] ?? { label: e.event ?? '', tone: 'quiet' as Tone }
              return (
                <tr key={e.seq}>
                  <td>{when(e.at)}</td>
                  <td>
                    <Link to={`/console/shops/${e.customer_id}`}>{e.shop_name ?? e.customer_id}</Link>
                  </td>
                  <td>
                    <Tag tone={kind.tone}>{kind.label}</Tag>
                    {e.reasons && e.reasons.length > 0 && <div className="small muted">{e.reasons.map(skipLabel).join(', ')}</div>}
                  </td>
                  <td className="right">{e.overdue.paise !== null ? rupees(e.overdue.paise) : '—'}</td>
                  <td className="small muted">{e.actor === 'schedule' ? 'Daily run' : 'You'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}
