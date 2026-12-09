import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import type { StorefrontInfo } from '../lib/types'

/** localStorage key for the chosen storefront; the URL carries the same choice as ?shop=KEY. */
export const SHOP_KEY = 'thokdesk.shop'
const PARAM = 'shop'

interface ShopContext {
  /** The chosen storefront key, or null for all shops. */
  shop: string | null
  setShop: (key: string | null) => void
}

const Ctx = createContext<ShopContext>({ shop: null, setShop: () => {} })

function fromUrl(search: string): string | null {
  return new URLSearchParams(search).get(PARAM) || null
}

function fromStorage(): string | null {
  try {
    return localStorage.getItem(SHOP_KEY) || null
  } catch {
    return null
  }
}

function toStorage(key: string | null) {
  try {
    if (key) localStorage.setItem(SHOP_KEY, key)
    else localStorage.removeItem(SHOP_KEY)
  } catch {
    /* private mode: the choice lasts for this visit */
  }
}

/** The console's chosen shop. Read from the URL first, then localStorage, and kept in both. */
export function ShopProvider({ children, known }: { children: ReactNode; known?: StorefrontInfo[] }) {
  const location = useLocation()
  const navigate = useNavigate()
  const [chosen, setChosen] = useState<string | null>(() => fromUrl(window.location.search) ?? fromStorage())

  // An unknown key (an old link, a renamed storefront) means all shops, once the desk has said who exists.
  const shop = chosen && (!known || known.some((s) => s.key === chosen)) ? chosen : null

  // A link or the back button changed ?shop=: follow it (state adjusted while rendering).
  const urlShop = fromUrl(location.search)
  const [seenUrl, setSeenUrl] = useState(urlShop)
  if (urlShop !== seenUrl) {
    setSeenUrl(urlShop)
    if (urlShop) setChosen(urlShop)
  }

  // Keep localStorage and the URL showing the choice.
  useEffect(() => {
    toStorage(shop)
    if (!urlShop && shop) {
      const p = new URLSearchParams(location.search)
      p.set(PARAM, shop)
      navigate({ pathname: location.pathname, search: `?${p}`, hash: location.hash }, { replace: true })
    }
  }, [shop, urlShop, location.pathname, location.search, location.hash, navigate])

  const setShop = useCallback(
    (key: string | null) => {
      setChosen(key)
      const p = new URLSearchParams(window.location.search)
      if (key) p.set(PARAM, key)
      else p.delete(PARAM)
      const search = p.toString()
      navigate({ pathname: window.location.pathname, search: search ? `?${search}` : '' }, { replace: true })
    },
    [navigate],
  )

  const value = useMemo(() => ({ shop, setShop }), [shop, setShop])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useShop(): ShopContext {
  return useContext(Ctx)
}
