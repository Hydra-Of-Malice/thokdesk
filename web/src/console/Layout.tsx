import clsx from 'clsx'
import { Suspense, useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  ArrowUpRight,
  Boxes,
  ClipboardCheck,
  IndianRupee,
  LayoutDashboard,
  Menu,
  ReceiptText,
  Settings2,
  ShieldAlert,
  Sparkles,
  Store,
  Truck,
  X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ApiError } from '../lib/api'
import { LiveProvider, useLive } from '../lib/live'
import { useKillSwitch, useMeta, useQueue } from '../lib/queries'
import { Button, Loading, useToast } from '../components/ui'
import { Wordmark } from '../components/Wordmark'
import { SignIn } from './SignIn'
import './console.css'

type NavItem = { to: string; label: string; icon: LucideIcon; end?: boolean; badge?: boolean }

const NAV: { key: string; title: string; items: NavItem[] }[] = [
  {
    key: 'desk',
    title: 'Desk',
    items: [
      { to: '/console', label: 'Today', icon: LayoutDashboard, end: true },
      { to: '/console/queue', label: 'Approvals', icon: ClipboardCheck, badge: true },
      { to: '/console/orders', label: 'Orders', icon: ReceiptText },
    ],
  },
  {
    key: 'business',
    title: 'Business',
    items: [
      { to: '/console/shops', label: 'Shops', icon: Store },
      { to: '/console/stock', label: 'Stock', icon: Boxes },
      { to: '/console/money', label: 'Money', icon: IndianRupee },
    ],
  },
  {
    key: 'planning',
    title: 'Planning and safety',
    items: [
      { to: '/console/insights', label: 'Insights', icon: Sparkles },
      { to: '/console/replenishment', label: 'Restock', icon: Truck },
      { to: '/console/guard', label: 'Guard', icon: ShieldAlert },
    ],
  },
]

const SETTINGS: NavItem = { to: '/console/settings', label: 'Settings', icon: Settings2 }

function RailLink({ item, waiting }: { item: NavItem; waiting: number }) {
  const { to, label, icon: Icon, end, badge } = item
  return (
    <NavLink to={to} end={end} className={({ isActive }) => clsx('rail-link', isActive && 'is-on')}>
      <Icon aria-hidden />
      <span>{label}</span>
      {badge && waiting > 0 && (
        <em className="rail-badge" aria-label={`${waiting} waiting`}>
          {waiting}
        </em>
      )}
    </NavLink>
  )
}

export function ConsoleLayout() {
  const meta = useMeta()
  if (meta.isLoading) {
    return (
      <div className="console-boot">
        <Wordmark />
        <Loading label="Opening the desk" />
      </div>
    )
  }
  if (meta.error instanceof ApiError && meta.error.status === 401) {
    return <SignIn onDone={() => meta.refetch()} />
  }
  return (
    <LiveProvider enabled={!meta.error}>
      <Shell />
    </LiveProvider>
  )
}

function Shell() {
  const meta = useMeta()
  const queue = useQueue()
  const live = useLive()
  const kill = useKillSwitch()
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const location = useLocation()
  useEffect(() => setOpen(false), [location.pathname])

  const waiting = queue.data?.total ?? 0
  const killed = meta.data?.kill_switch ?? false

  async function toggleKill() {
    const next = !killed
    try {
      await kill.mutateAsync(next)
      toast(next ? 'Replies paused. Nothing goes to shops until you resume.' : 'Replies resumed.', next ? 'khata' : 'patti')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not change the switch', 'khata')
    }
  }

  return (
    <div className={clsx('console', killed && 'is-killed')}>
      <aside className={clsx('rail', open && 'is-open')}>
        <div className="rail-top">
          <Link to="/" className="rail-brand" aria-label="ThokDesk home">
            <Wordmark />
          </Link>
          <button className="rail-close" onClick={() => setOpen(false)} aria-label="Close menu">
            <X />
          </button>
        </div>
        <nav className="rail-nav" aria-label="Console">
          {NAV.map((group) => (
            <div className="rail-group" key={group.key} role="group" aria-labelledby={`rail-${group.key}`}>
              <p className="rail-group-title" id={`rail-${group.key}`}>
                {group.title}
              </p>
              {group.items.map((item) => (
                <RailLink key={item.to} item={item} waiting={waiting} />
              ))}
            </div>
          ))}
        </nav>
        <div className="rail-foot">
          <Link to="/demo" className="rail-demo">
            Live demo
            <span>Send an order as a shop</span>
            <ArrowUpRight aria-hidden />
          </Link>
          <RailLink item={SETTINGS} waiting={0} />
          <div className="rail-meta">
            <span className={clsx('live-dot', live.connected && 'is-on')} aria-hidden />
            {live.connected ? 'Live updates' : 'Reconnecting'}, {meta.data?.mode === 'live' ? 'live models' : 'offline models'}
          </div>
        </div>
      </aside>
      {open && <div className="rail-scrim" onClick={() => setOpen(false)} aria-hidden />}

      <div className="console-main">
        <header className="topbar">
          <button className="topbar-menu" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu />
          </button>
          <div className="topbar-who">
            <strong>{meta.data?.distributor.replace(/\s*\(synthetic demo\)/i, '') ?? 'ThokDesk'}</strong>
            <span>
              {meta.data
                ? new Date(meta.data.business_date).toLocaleDateString('en-IN', {
                    weekday: 'short',
                    day: 'numeric',
                    month: 'short',
                  })
                : ''}
              {meta.data?.whatsapp ? ', WhatsApp connected' : ', web chat only'}
            </span>
          </div>
          <div className={clsx('kill', killed && 'is-on')}>
            <span className="kill-text">{killed ? 'Replies paused' : 'Replies on'}</span>
            <Button size="sm" variant={killed ? 'primary' : 'quiet'} onClick={toggleKill} busy={kill.isPending}>
              {killed ? 'Resume replies' : 'Pause all replies'}
            </Button>
          </div>
        </header>
        {killed && (
          <div className="kill-banner" role="status">
            The kill switch is on. Shops get no replies until you resume them.
          </div>
        )}
        <main className="console-page">
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  )
}
