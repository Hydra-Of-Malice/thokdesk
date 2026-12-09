// Response shapes of the ThokDesk owner API (/api/v1). Money always arrives as paise plus a
// display string the server formats in Indian digit grouping.

export interface Money {
  paise: number | null
  display: string | null
}

export type OrderStatus =
  | 'received'
  | 'needs_clarification'
  | 'awaiting_customer_confirmation'
  | 'awaiting_owner_approval'
  | 'approved'
  | 'dispatched'
  | 'delivered'
  | 'held'
  | 'rejected'
  | 'cancelled'
  | 'expired'

export interface Meta {
  distributor: string
  business_date: string
  version: string
  mode: 'fake' | 'live'
  whatsapp: boolean
  kill_switch: boolean
  ready: boolean
  order_statuses: OrderStatus[]
  categories: string[]
  areas: string[]
  guest_demo?: GuestDemo
  /** The demo storefronts, in menu order (the shop picker). */
  storefronts?: StorefrontInfo[]
}

export interface StorefrontInfo {
  key: string
  name: string
  blurb: string
}

/** The WhatsApp guest demo, as GET /api/v1/meta reports it. */
export interface GuestDemo {
  enabled: boolean
  number: string | null
  join_text: string
  /** The demo seller code a visitor types to play the seller (a demo convenience). */
  seller_code?: string | null
  ttl_hours: number
  credit_limit_paise: number
}

export interface QueueAction {
  decision: 'approve' | 'reject'
  target: 'order' | 'price'
  label: string
}

export interface OrderSummary {
  order_id: string
  version: number
  status: OrderStatus
  customer_id: string
  shop_name: string | null
  area: string | null
  channel: string
  input_kind: string
  language: string
  line_count: number
  subtotal: Money
  reason_codes: string[]
  price_request_pending: boolean
  /** Names of the storefronts the order belongs to. */
  storefronts?: string[]
  /** Placed by a guest WhatsApp demo shop (a visitor trying the desk). */
  guest?: boolean
  created_at: string
  updated_at: string
  actions?: QueueAction[]
}

export interface Paged<T> {
  total: number
  items: T[]
  limit?: number
  offset?: number
}

export interface ViewLine {
  no: number
  heard: string | null
  product: string | null
  qty: string | null
  unit: string | null
  pieces: number | null
  filled: number | null
  unit_price: string | null
  unit_price_per: string | null
  total: string | null
  basis: string | null
  status: string
  confidence: number | null
  match: string | null
  reasons: string[]
}

export interface ViewAction {
  label: string
  route: 'approve' | 'reject'
  token: string
  style: string
  target: 'order' | 'price'
}

export interface Negotiation {
  [key: string]: unknown
}

export interface OrderView {
  order_id: string
  version: number
  status: OrderStatus
  shop: string | null
  area: string | null
  channel: string
  input_kind: string
  language: string
  created: string
  subtotal: string
  reasons: string[]
  lines: ViewLine[]
  negotiation: Record<string, unknown> | null
  actions: ViewAction[]
}

export interface Candidate {
  sku_id: string
  score: number
  features: Record<string, number>
}

export interface OrderLine {
  line_no: number
  draft: {
    raw_text: string
    product_text: string
    quantity: string | null
    unit: string | null
    quantity_text: string | null
    source: string
  }
  match: {
    status: string
    sku_id: string | null
    confidence: number | null
    candidates: Candidate[]
    reason_codes?: string[]
  } | null
  sku_id: string | null
  unit: string | null
  qty_in_unit: string | null
  qty_pieces: number | null
  filled_pieces: number | null
  quote: {
    unit_price_paise: number
    line_total_paise: number
    basis: string
    next_slab: unknown
  } | null
  status: string
  reason_codes: string[]
}

export interface Order {
  order_id: string
  customer_id: string
  channel: string
  source_message_ids: string[]
  input_kind: string
  language: string
  lines: OrderLine[]
  status: OrderStatus
  version: number
  subtotal_paise: number
  reason_codes: string[]
  negotiations: Record<string, unknown>[]
  created_at: string
  updated_at: string
}

export interface AuditEntry {
  seq: number
  event: string
  at: string
  order_id: string | null
  payload: Record<string, unknown>
}

export interface OrderDetail {
  summary: OrderSummary
  order: Order
  view: OrderView
  audit: AuditEntry[]
}

/** Response of POST /orders/{id}/decision: the order as saved after the desk applied the tap. */
export interface DecisionResult extends Omit<OrderDetail, 'audit'> {
  settled: boolean
  previous_status: OrderStatus
}

export interface Customer {
  customer_id: string
  shop_name: string
  contact_name: string | null
  /** Empty for a guest demo shop: its number is a visitor's real phone and is never sent. */
  wa_id: string
  guest?: boolean
  area: string
  tier: string
  preferred_language: string
  sender_tier: string
  price_list_id: string
  gst_state_code: string | null
  outstanding?: Money
  overdue?: Money
  oldest_overdue_days?: number
  credit_limit?: Money
}

export interface OpenInvoice {
  invoice_id: string
  issued_on: string
  due_on: string
  amount: Money
  paid: Money
  outstanding: Money
  days_overdue: number
}

export interface Ledger {
  as_of: string
  credit_limit: Money
  credit_days: number
  outstanding: Money
  overdue: Money
  headroom: Money
  oldest_overdue_days: number
  open_invoices: OpenInvoice[]
}

export interface UsualItem {
  sku_id: string
  name: string
  times_ordered: number
  median_qty_pieces: number
  max_qty_pieces: number
  last_ordered_on: string
}

export interface CustomerDetail {
  customer: Customer
  buyer_item_codes: Record<string, string>
  ledger: Ledger
  usual_items: UsualItem[]
  recent_orders: OrderSummary[]
  order_count: number
}

export interface StockLevel {
  on_hand_pieces: number
  reserved_pieces: number
  available_pieces: number
}

export interface Sku {
  sku_id: string
  name: string
  brand: string
  category: string
  variant: string | null
  pack_size: string
  mrp: Money
  price_point: Money
  pieces_per_case: number
  pieces_per_inner: number | null
  pieces_per_strip: number | null
  hsn: string
  gst_percent: number
  active: boolean
  stock: StockLevel
}

export interface SkuDetail extends Sku {
  aliases: string[]
  prices: {
    price_list_id: string
    price_list: string
    list: { unit: string; paise: number; display: string }[]
    slabs: { unit?: string; min_qty?: number; paise?: number; display?: string }[]
  }[]
  moq: { unit: string; min_qty: number }[]
}

export interface StockRow extends StockLevel {
  sku_id: string
  name: string
  low: boolean
}

export interface Invoice {
  invoice_id: string
  customer_id: string
  issued_on: string
  due_on: string
  order_id: string | null
  gst_state_code: string | null
  status: 'open' | 'paid'
  total: Money
  paid: Money
  outstanding: Money
}

export interface Payment {
  payment_id?: string
  customer_id: string
  amount: Money
  mode: string
  reference: string | null
  received_on: string
  allocations?: { invoice_id: string; amount: Money }[]
  unallocated?: Money
  [key: string]: unknown
}

export interface PaymentClaim {
  claim_id: string
  customer_id: string
  status: string
  text?: string | null
  [key: string]: unknown
}

export interface Stats {
  window: { days: number; from: string; to: string }
  /** ISO time of the newest stored order, or null when there is none. */
  last_order_at: string | null
  orders: {
    total: number
    by_status: Partial<Record<OrderStatus, number>>
    open: number
    booked: number
    approval_rate: number | null
  }
  value: {
    approved: Money
    awaiting_approval: Money
    average_approved_order: Money
  }
  lines: {
    total: number
    auto_accepted: number
    coverage: number | null
    mean_match_confidence: number | null
  }
  negotiation: { asks: number; by_band: Record<string, number>; waiting_for_owner: number }
  mix: {
    input_kind: Record<string, number>
    language: Record<string, number>
    channel: Record<string, number>
  }
  top_skus: { sku_id: string; name?: string; pieces?: number; value?: Money }[]
  top_shops: { customer_id: string; shop_name?: string; orders?: number; value?: Money }[]
  per_day: { date: string; orders: number; approved: number; value_paise: number }[]
  blocked_replies: number
  /** Measured model calls (app.metering): server time from message to read-back, SIE calls. */
  models?: {
    readback_seconds: { n: number; median: number | null; p95: number | null }
    sie_calls_per_order: { n: number; median: number | null }
    /** SIE credits as SIE itself reported them in each response, summed per order. */
    sie_credits_per_order?: { n: number; median: number | null; p90: number | null; total: number }
    by_model: Record<string, { calls: number; median_ms: number; credits?: number }>
    failed_calls: number
    cost_per_order:
      | null
      | {
          estimate_usd: number
          basis: string
          priced_models: string[]
          unpriced_models: string[]
          orders: number
        }
  }
}

export interface BlockedReply {
  order_id: string | null
  text: string
  reasons: string[]
  violations: { kind: string; text: string; detail: string }[]
  at?: string
  [key: string]: unknown
}

export interface PricingPolicy {
  agent_band_bp: number
  max_negotiation_rounds: number
  offer_validity_hours: number
  mov_by_tier: Record<string, Money>
}

export type RulesPolicy = Record<string, number | boolean>

export interface OpsMetrics {
  version: string
  uptime_s: number
  mode: string
  ready: boolean
  warmup_error: string | null
  kill_switch: boolean
  whatsapp: boolean
  orders: { total: number; by_status: Record<string, number> }
  inbox: { pending: number; done: number; failed: number }
  inbox_failed: unknown[]
  worker: { pending: number }
  delivery_failures: number
  audit_chain_ok: boolean
}

export interface ChatEntry {
  seq: number
  direction: 'in' | 'out'
  text: string | null
  at: string
  order_id: string | null
  attachment: string | null
  buttons: { id: string; title: string }[]
}

/** One numbered item of a demo storefront, priced per case as on WhatsApp. */
export interface StoreItem {
  number: number
  sku_id: string
  name: string
  pieces_per_case: number
  case_price: Money
}

/** A demo seller on the buyer page; its number is the one a buyer replies on WhatsApp. */
export interface Storefront {
  number: number
  key: string
  name: string
  blurb: string
  items: StoreItem[]
}

export interface Storefronts {
  menu_on: boolean
  seller_code: string
  seller_session_hours: number
  storefronts: Storefront[]
}

/** A guest demo order on the seller page, with the storefront it was placed at. */
export interface SellerOrder extends OrderSummary {
  storefront: string | null
}

export interface SellerDesk {
  storefronts: string[]
  waiting: SellerOrder[]
  decided: SellerOrder[]
}

/** GET /health: liveness of the deployed desk. */
export interface Health {
  status: string
  version?: string
  mode: string
  whatsapp: boolean
  kill_switch?: boolean
  queue: number
  error?: string
}
