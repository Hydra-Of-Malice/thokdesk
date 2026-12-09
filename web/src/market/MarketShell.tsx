import clsx from 'clsx'
import type { ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'
import { ShoppingBasket, Store } from 'lucide-react'
import { Wordmark } from '../components/Wordmark'
import '../landing/landing.css'
import './market.css'

/** The frame shared by /buyer and /seller: the landing nav with a buyer / seller switch. */
export function MarketShell({ children }: { children: ReactNode }) {
  return (
    <div className="ld mk">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="ld-nav">
        <div className="ld-nav-in">
          <Link to="/" aria-label="ThokDesk home" className="ld-nav-brand">
            <Wordmark />
          </Link>
          <nav className="mk-switch" aria-label="Demo role">
            <NavLink to="/buyer" className={({ isActive }) => clsx('mk-switch-item', isActive && 'is-on')}>
              <ShoppingBasket aria-hidden /> Buyer
            </NavLink>
            <NavLink to="/seller" className={({ isActive }) => clsx('mk-switch-item', isActive && 'is-on')}>
              <Store aria-hidden /> Seller
            </NavLink>
          </nav>
          <div className="ld-nav-cta">
            <Link to="/demo" className="btn btn-sm btn-ghost ld-nav-demo">
              Live demo
            </Link>
            <Link to="/console" className="btn btn-sm btn-primary">
              Open console
            </Link>
          </div>
        </div>
      </header>
      <main id="main" className="mk-main">
        {children}
      </main>
      <footer className="ld-foot">
        <div className="ld-foot-in">
          <Wordmark />
          <div className="ld-foot-text">
            <p>Shops, sellers and prices on these pages are synthetic demo data.</p>
          </div>
          <nav aria-label="Footer">
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
