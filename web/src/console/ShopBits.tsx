import { Tag } from '../components/ui'
import { useShop } from './shop'

/** One muted line at the top of a page that covers the whole distributor, whatever shop is chosen. */
export function ShopNote() {
  const { shop } = useShop()
  if (!shop) return null
  return <p className="shop-note">Shows all shops. This page covers the whole distributor.</p>
}

/** The storefronts an order belongs to, as small tags. Shown only while the view is "All shops". */
export function StorefrontTags({ names }: { names?: string[] }) {
  const { shop } = useShop()
  if (shop || !names?.length) return null
  return (
    <span className="shop-tags">
      {names.map((name) => (
        <Tag key={name} title="The storefront this order belongs to">
          {name}
        </Tag>
      ))}
    </span>
  )
}
