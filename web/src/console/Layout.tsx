import clsx from 'clsx'
import { Suspense, useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  ArrowUpRight,
  Boxes,
  ChevronDown,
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
  WifiOff,
  X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { ApiError } from '../lib/api'
import { LiveProvider, useLive } from '../lib/live'
import { useKillSwitch, useMeta, useQueue } from '../lib/queries'
import { Button, Loading, useToast } from '../components/ui'
import { Wordmark } from '../components/Wordmark'
import { ReadyToasts } from './ReadyToasts'
import { ShopProvider, useShop } from './shop'
import { distributorName, isSynthetic, useMediaQuery, useStoredFlag } from './data'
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
const HINT_KEY = 'thokdesk.console.first-run-hint'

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
  if (meta.error && !meta.data) {
    return <Unreachable error={meta.error} busy={meta.isFetching} retry={() => meta.refetch()} />
  }
  return (
    <ShopProvider known={meta.data?.storefronts}>
      <LiveProvider enabled={!meta.error}>
        <Shell />
      </LiveProvider>
    </ShopProvider>
  )
}

/** The server did not answer: say so, instead of opening an empty desk. */
function Unreachable({ error, busy, retry }: { error: unknown; busy: boolean; retry: () => void }) {
  const detail = error instanceof ApiError ? `The server answered ${error.status}: ${error.message}` : 'The server did not answer.'
  return (
    <div className="console-down">
      <div className="console-down-card" role="alert">
        <Wordmark />
        <span className="console-down-icon" aria-hidden>
          <WifiOff />
        </span>
        <h1>Cannot reach the order desk</h1>
        <p>
          {detail} Orders and replies keep running on the server; this screen just cannot see them yet. A hosted demo can
          take a minute to wake up.
        </p>
        <div className="console-down-actions">
          <Button variant="primary" onClick={retry} busy={busy}>
            Try again
          </Button>
          <Link to="/" className="btn btn-ghost btn-md">
            Back to the home page
          </Link>
        </div>
      </div>
    </div>
  )
}

function Shell() {
  const meta = useMeta()
  const queue = useQueue()
  const live = useLive()
  const kill = useKillSwitch()
  const toast = useToast()
  const location = useLocation()
  const narrow = useMediaQuery('(max-width: 900px)')
  // The rail opens for the page it was opened on, so any navigation closes it.
  const [openAt, setOpenAt] = useState<string | null>(null)
  const open = narrow && openAt === location.pathname
  const menuRef = useRef<HTMLButtonElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const wasOpen = useRef(false)
  const [hintGone, dismissHint] = useStoredFlag(HINT_KEY)

  useEffect(() => {
    if (open) closeRef.current?.focus()
    else if (wasOpen.current && narrow) menuRef.current?.focus()
    wasOpen.current = open
  }, [open, narrow])

  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpenAt(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const waiting = queue.data?.total ?? 0
  const killed = meta.data?.kill_switch ?? false
  const synthetic = isSynthetic(meta.data)
  const name = distributorName(meta.data)
  const { shop, setShop } = useShop()
  const fronts = meta.data?.storefronts ?? []
  const front = fronts.find((f) => f.key === shop)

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
      <aside
        id="console-rail"
        className={clsx('rail', open && 'is-open')}
        inert={narrow && !open}
        aria-label="Console menu"
        {...(narrow && open ? { role: 'dialog', 'aria-modal': true } : {})}
      >
        <div className="rail-top">
          <Link to="/" className="rail-brand" aria-label="ThokDesk home">
            <Wordmark />
          </Link>
          <button ref={closeRef} className="rail-close" onClick={() => setOpenAt(null)} aria-label="Close menu">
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
      {open && <div className="rail-scrim" onClick={() => setOpenAt(null)} aria-hidden />}

      <div className="console-main">
        <header className="topbar">
          <button
            ref={menuRef}
            className="topbar-menu"
            onClick={() => setOpenAt(location.pathname)}
            aria-label="Open menu"
            aria-expanded={open}
            aria-controls="console-rail"
          >
            <Menu />
          </button>
          <div className="topbar-who">
            {fronts.length > 0 ? (
              <label className="shop-pick">
                <span className="sr-only">Shop to look at</span>
                <select
                  value={front ? front.key : ''}
                  onChange={(e) => setShop(e.target.value || null)}
                  aria-label="Shop to look at"
                >
                  <option value="">All shops: {name}</option>
                  {fronts.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.name}
                    </option>
                  ))}
                </select>
                <ChevronDown aria-hidden />
              </label>
            ) : (
              <strong>{name}</strong>
            )}
            {synthetic && (
              <span className="synthetic-pill" title="Every shop, order and rupee in this console is made up for the demo.">
                <span className="synthetic-long">Synthetic demo data</span>
                <span className="synthetic-short" aria-hidden>
                  Synthetic data
                </span>
              </span>
            )}
            <span className="topbar-date">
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
        {!hintGone && (
          <div className="first-run" role="note">
            <p>
              First time here?{synthetic ? ' The shops, orders and money below are synthetic demo data.' : ''} Send an order
              as a shop from the <Link to="/demo">live demo</Link>, confirm the read-back, and it lands in Approvals for your
              tap.
            </p>
            <button type="button" className="first-run-close" onClick={dismissHint} aria-label="Dismiss this tip">
              <X aria-hidden />
            </button>
          </div>
        )}
        <main className="console-page">
          <Suspense fallback={<Loading />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
      <ReadyToasts />
    </div>
  )
}
