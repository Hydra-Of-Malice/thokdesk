import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { lazy, Suspense } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { ApiError } from './lib/api'
import { Loading, ToastProvider } from './components/ui'
import { ConsoleLayout } from './console/Layout'

const Landing = lazy(() => import('./landing/Landing'))
const Demo = lazy(() => import('./demo/Demo'))
const Judge = lazy(() => import('./judge/Judge'))
const Brief = lazy(() => import('./brief/Brief'))
const Status = lazy(() => import('./status/Status'))
const Kiro = lazy(() => import('./kiro/Kiro'))
const Buyer = lazy(() => import('./market/Buyer'))
const Seller = lazy(() => import('./market/Seller'))
const Today = lazy(() => import('./console/pages/Today'))
const Queue = lazy(() => import('./console/pages/Queue'))
const Orders = lazy(() => import('./console/pages/Orders'))
const OrderDetail = lazy(() => import('./console/pages/OrderDetail'))
const Shops = lazy(() => import('./console/pages/Shops'))
const ShopDetail = lazy(() => import('./console/pages/ShopDetail'))
const Stock = lazy(() => import('./console/pages/Stock'))
const Money = lazy(() => import('./console/pages/Money'))
const Insights = lazy(() => import('./console/pages/Insights'))
const Replenishment = lazy(() => import('./console/pages/Replenishment'))
const Guard = lazy(() => import('./console/pages/Guard'))
const Settings = lazy(() => import('./console/pages/Settings'))

const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: true,
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    },
  },
})

function NotFound() {
  return (
    <div style={{ display: 'grid', placeItems: 'center', minHeight: '60dvh', textAlign: 'center', gap: 12 }}>
      <div>
        <h1 style={{ fontSize: '3rem', fontStretch: '80%' }}>No page here</h1>
        <p>
          Go back to the <a href="/console">order desk</a>.
        </p>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <QueryClientProvider client={client}>
      <ToastProvider>
        <BrowserRouter>
          <Suspense fallback={<Loading />}>
            <Routes>
              <Route path="/" element={<Landing />} />
              <Route path="/demo" element={<Demo />} />
              <Route path="/judge" element={<Judge />} />
              <Route path="/brief" element={<Brief />} />
              <Route path="/status" element={<Status />} />
              <Route path="/kiro" element={<Kiro />} />
              <Route path="/buyer" element={<Buyer />} />
              <Route path="/seller" element={<Seller />} />
              <Route path="/console" element={<ConsoleLayout />}>
                <Route index element={<Today />} />
                <Route path="queue" element={<Queue />} />
                <Route path="orders" element={<Orders />} />
                <Route path="orders/:id" element={<OrderDetail />} />
                <Route path="shops" element={<Shops />} />
                <Route path="shops/:id" element={<ShopDetail />} />
                <Route path="stock" element={<Stock />} />
                <Route path="money" element={<Money />} />
                <Route path="insights" element={<Insights />} />
                <Route path="replenishment" element={<Replenishment />} />
                <Route path="guard" element={<Guard />} />
                <Route path="settings" element={<Settings />} />
              </Route>
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  )
}
