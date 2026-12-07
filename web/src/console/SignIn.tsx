import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, setToken } from '../lib/api'
import { Button, Field } from '../components/ui'
import { Wordmark } from '../components/Wordmark'

export function SignIn({ onDone }: { onDone: () => void }) {
  const [token, setValue] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setToken(token.trim())
    try {
      await api.get('/api/v1/meta')
      onDone()
    } catch (err) {
      setToken('')
      setError(
        err instanceof ApiError && err.status === 429
          ? 'Too many wrong tries. Wait a few minutes and try again.'
          : 'That password did not open the desk. Check OWNER_DASHBOARD_TOKEN on the server.',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="signin">
      <form className="signin-card" onSubmit={submit}>
        <Link to="/" aria-label="ThokDesk home">
          <Wordmark />
        </Link>
        <h1>Open your order desk</h1>
        <p>Only the owner can see orders, shops and money. Enter the dashboard password set on the server.</p>
        <Field label="Owner password">
          <input type="password" value={token} onChange={(e) => setValue(e.target.value)} autoFocus autoComplete="current-password" required />
        </Field>
        {error && <p className="signin-error">{error}</p>}
        <Button variant="primary" size="lg" busy={busy} type="submit">
          Open the desk
        </Button>
      </form>
    </div>
  )
}
