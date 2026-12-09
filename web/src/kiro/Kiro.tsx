import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowUpRight, Check, ChevronDown, Copy } from 'lucide-react'
import { useId, useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Wordmark } from '../components/Wordmark'
import { ApiError, api } from '../lib/api'
import type { OrderSummary, Paged } from '../lib/types'
import manifestJson from './manifest.json'
import '../landing/landing.css'
import './kiro.css'

const REPO = 'https://github.com/Hydra-Of-Malice/thokdesk'

interface Spec {
  slug: string
  title: string
  intro: string
  requirements: { id: string; title: string }[]
  ears_count: number
  tasks: { text: string; done: boolean }[]
  files: string[]
}
interface Steering {
  name: string
  file: string
  inclusion: string
  patterns: string[]
  description: string
}
interface Hook {
  name: string
  file: string
  description: string
  when: { event: string; pattern: string }
  then: { type: string; text: string }
}
interface Manifest {
  specs: Spec[]
  steering: Steering[]
  hooks: Hook[]
  agent: { name: string; file: string; description: string; tools: string[]; resources: string[]; run_command: string }
  mcp: { name: string; command: string; env_vars: string[]; disabled: boolean }[]
  mcp_tools: { name: string; description: string }[]
}

const manifest = manifestJson as Manifest

const blob = (path: string) => `${REPO}/blob/main/${path}`
const tree = (path: string) => `${REPO}/tree/main/${path}`

function GitLink({ path, dir, children }: { path: string; dir?: boolean; children?: ReactNode }) {
  return (
    <a href={dir ? tree(path) : blob(path)} className="ld-link kr-file" target="_blank" rel="noreferrer">
      <span className="num">{children ?? path}</span>
      <ArrowUpRight aria-hidden />
    </a>
  )
}

function tasksOf(specs: Spec[]) {
  const all = specs.flatMap((s) => s.tasks)
  return { done: all.filter((t) => t.done).length, total: all.length }
}

function Counts() {
  const tasks = tasksOf(manifest.specs)
  const items: [string, string][] = [
    [String(manifest.specs.length), 'specs'],
    [String(manifest.specs.reduce((n, s) => n + s.ears_count, 0)), 'EARS requirement lines'],
    [`${tasks.done} / ${tasks.total}`, 'tasks done'],
    [String(manifest.steering.length), 'steering files'],
    [String(manifest.hooks.length), 'hooks'],
    [String(manifest.mcp_tools.length), 'MCP tools'],
  ]
  return (
    <dl className="kr-counts">
      {items.map(([n, label]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd className="num">{n}</dd>
        </div>
      ))}
    </dl>
  )
}

const KIRO_SPEC = 'kiro-showcase'

function Flow() {
  const steps: { title: string; text: string; files: string[] }[] = [
    {
      title: 'Steering gives context',
      text: 'Markdown files that Kiro reads before it writes anything: the product rules, the stack and the checks, the repository map.',
      files: manifest.steering.filter((s) => s.inclusion === 'always').map((s) => s.file),
    },
    {
      title: 'A spec before code',
      text: 'Requirements in EARS form (“WHEN … THE SYSTEM SHALL …”), a design, and a numbered task list that links each task to a requirement.',
      files: [`.kiro/specs/${KIRO_SPEC}/requirements.md`, `.kiro/specs/${KIRO_SPEC}/design.md`, `.kiro/specs/${KIRO_SPEC}/tasks.md`],
    },
    {
      title: 'Kiro implements and ticks tasks',
      text: 'Kiro works through the task list in order and ticks each box when the work is done. Every spec below shows its tasks and the files they touched.',
      files: ['scripts/check_kiro_specs.py'],
    },
    {
      title: 'Hooks and CI check it',
      text: 'Hooks run lint, tests and the spec checks as files change. CI runs the spec check, the manifest check and the tests again on every push.',
      files: [...new Set(manifest.hooks.map((h) => h.file)), '.github/workflows/ci.yml'],
    },
  ]
  return (
    <ol className="kr-flow">
      {steps.map((s, i) => (
        <li key={s.title}>
          <span className="kr-no num">{i + 1}</span>
          <h3>{s.title}</h3>
          <p>{s.text}</p>
          <ul className="kr-files">
            {s.files.map((f) => (
              <li key={f}>
                <GitLink path={f}>{f.split('/').slice(-2).join('/')}</GitLink>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  )
}

function SpecRow({ spec }: { spec: Spec }) {
  const [open, setOpen] = useState(false)
  const panel = useId()
  const done = spec.tasks.filter((t) => t.done).length
  return (
    <li className="kr-spec">
      <h3>
        <button type="button" className="kr-spec-btn" aria-expanded={open} aria-controls={panel} onClick={() => setOpen(!open)}>
          <span className="kr-spec-name num">{spec.slug}</span>
          <span className="kr-spec-meta num">
            {done} of {spec.tasks.length} tasks done
          </span>
          <ChevronDown aria-hidden className="kr-chev" />
        </button>
      </h3>
      <div id={panel} role="region" aria-label={`${spec.slug} details`} hidden={!open} className="kr-spec-body">
        {spec.intro ? <p className="kr-intro">{spec.intro}</p> : <p className="kr-missing">No intro paragraph found in requirements.md.</p>}
        <div className="kr-cols">
          <div>
            <h4>
              Requirements <span className="num">({spec.requirements.length})</span>
            </h4>
            <ul className="kr-reqs">
              {spec.requirements.map((r) => (
                <li key={r.id}>
                  <b className="num">{r.id}</b> {r.title}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h4>
              Tasks <span className="num">({done} of {spec.tasks.length})</span>
            </h4>
            <ul className="kr-tasks">
              {spec.tasks.map((t, i) => (
                <li key={i} className={t.done ? 'is-done' : ''}>
                  <span className="kr-tick" aria-hidden>
                    {t.done ? <Check /> : null}
                  </span>
                  <span className="sr-only">{t.done ? 'Done: ' : 'Not done: '}</span>
                  {t.text}
                </li>
              ))}
            </ul>
          </div>
        </div>
        <h4>Files in the design and tasks</h4>
        {spec.files.length ? (
          <ul className="kr-files kr-files-row">
            {spec.files.map((f) => (
              <li key={f}>
                <GitLink path={f} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="kr-missing">No repository file paths are named in design.md or tasks.md.</p>
        )}
        <p className="kr-spec-links">
          <GitLink path={`.kiro/specs/${spec.slug}/requirements.md`}>requirements.md</GitLink>
          <GitLink path={`.kiro/specs/${spec.slug}/design.md`}>design.md</GitLink>
          <GitLink path={`.kiro/specs/${spec.slug}/tasks.md`}>tasks.md</GitLink>
        </p>
      </div>
    </li>
  )
}

function inclusionLabel(s: Steering): string {
  if (s.inclusion === 'fileMatch') return `fileMatch: ${s.patterns.join(', ')}`
  return s.inclusion
}

// --- Playground ----------------------------------------------------------------------------

interface ToolInfo {
  name: string
  description: string
  parameters: { name: string; type: string; required: boolean }[]
}
interface ToolRun {
  tool: string
  arguments: Record<string, unknown>
  masked: boolean
  result: unknown
}
interface Outcome {
  tool: string
  body?: ToolRun
  error?: string
  ms: number
}

/** An order id and its shop id from the live queue, or else the newest order; null when there is none. */
function useSeed() {
  return useQuery({
    queryKey: ['kiro', 'seed'],
    retry: false,
    staleTime: 30_000,
    queryFn: async () => {
      for (const path of ['/api/v1/queue?limit=1', '/api/v1/orders?limit=1']) {
        const page = await api.get<Paged<OrderSummary>>(path)
        const first = page.items[0]
        if (first) return { orderId: first.order_id, customerId: first.customer_id, from: path.split('?')[0] }
      }
      return null
    },
  })
}

function describeError(err: unknown): string {
  if (err instanceof ApiError) return `${err.status}: ${err.message}`
  return err instanceof Error ? err.message : 'The request failed'
}

function Playground() {
  const list = useQuery({ queryKey: ['kiro', 'tools'], retry: false, queryFn: () => api.get<{ tools: ToolInfo[] }>('/api/v1/kiro/tools') })
  const seed = useSeed()
  const [active, setActive] = useState<string | null>(null)
  const [typed, setTyped] = useState<Record<string, string>>({})
  const [outcome, setOutcome] = useState<Outcome | null>(null)

  const run = useMutation({
    mutationFn: async ({ tool, args }: { tool: string; args: Record<string, string> }) => {
      const t0 = performance.now()
      try {
        const body = await api.post<ToolRun>(`/api/v1/kiro/tools/${tool}`, args)
        return { tool, body, ms: Math.round(performance.now() - t0) } satisfies Outcome
      } catch (err) {
        return { tool, error: describeError(err), ms: Math.round(performance.now() - t0) } satisfies Outcome
      }
    },
    onSuccess: setOutcome,
  })

  const tools = list.data?.tools
  const info = (name: string) => tools?.find((t) => t.name === name)
  const seeded = (param: string): string => {
    if (param === 'order_id') return seed.data?.orderId ?? ''
    if (param === 'customer_id') return seed.data?.customerId ?? ''
    return ''
  }
  const value = (tool: string, param: string) => typed[`${tool}.${param}`] ?? seeded(param)
  const argsFor = (tool: string): Record<string, string> => {
    const args: Record<string, string> = {}
    for (const p of info(tool)?.parameters ?? []) {
      const v = value(tool, p.name).trim()
      if (v) args[p.name] = v
    }
    return args
  }
  const missingFor = (tool: string) => (info(tool)?.parameters ?? []).filter((p) => p.required && !value(tool, p.name).trim())

  const choose = (tool: string) => {
    setActive(tool)
    if (missingFor(tool).length === 0) run.mutate({ tool, args: argsFor(tool) })
  }

  const activeInfo = active ? info(active) : undefined
  const missing = active ? missingFor(active) : []
  const shown = outcome && outcome.tool === active ? outcome : null

  return (
    <div className="kr-play">
      <div className="kr-tools" role="group" aria-label="MCP tools">
        {manifest.mcp_tools.map((t) => (
          <button
            key={t.name}
            type="button"
            className={`kr-tool${active === t.name ? ' is-on' : ''}`}
            aria-pressed={active === t.name}
            disabled={run.isPending || !tools}
            onClick={() => choose(t.name)}
          >
            <span className="num">{t.name}</span>
            <span>{t.description}</span>
          </button>
        ))}
      </div>

      {list.isError ? (
        <p className="kr-error" role="alert">
          The tool list could not be loaded from GET /api/v1/kiro/tools ({describeError(list.error)}). The buttons stay off until it answers.
        </p>
      ) : null}

      {activeInfo ? (
        <form
          className="kr-args"
          onSubmit={(e) => {
            e.preventDefault()
            if (active && missing.length === 0) run.mutate({ tool: active, args: argsFor(active) })
          }}
        >
          {activeInfo.parameters.map((p) => (
            <label key={p.name}>
              <span className="num">
                {p.name}
                {p.required ? '' : ' (optional)'}
              </span>
              <input
                value={value(activeInfo.name, p.name)}
                inputMode={p.type === 'integer' ? 'numeric' : undefined}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => setTyped({ ...typed, [`${activeInfo.name}.${p.name}`]: e.target.value })}
              />
            </label>
          ))}
          <button type="submit" className="btn btn-md btn-primary" disabled={run.isPending || missing.length > 0}>
            {run.isPending ? 'Running…' : 'Run'}
          </button>
          {activeInfo.parameters.length === 0 ? <span className="kr-hint">This tool takes no arguments.</span> : null}
          {missing.length > 0 ? (
            <span className="kr-hint">
              {seed.isLoading
                ? 'Looking for a recent order to prefill…'
                : seed.data === null
                  ? 'No order is waiting or recorded on this desk, so there is nothing to prefill. Enter an id.'
                  : seed.isError
                    ? `Prefill failed (${describeError(seed.error)}). Enter an id.`
                    : 'Enter a value to run this tool.'}
            </span>
          ) : seed.data ? (
            <span className="kr-hint">Prefilled from {seed.data.from}.</span>
          ) : null}
        </form>
      ) : (
        <p className="kr-hint kr-pick">Pick a tool. Each one makes the same call Kiro makes through the MCP server.</p>
      )}

      <div className="kr-out" aria-live="polite">
        <div className="kr-out-head">
          <span className="num">
            {shown?.body
              ? `POST /api/v1/kiro/tools/${shown.tool} ${JSON.stringify(shown.body.arguments)}`
              : active
                ? `POST /api/v1/kiro/tools/${active}`
                : 'No call yet'}
          </span>
          {shown ? <span className="num">{shown.ms} ms in your browser</span> : null}
        </div>
        {run.isPending ? (
          <pre className="kr-pre">Running…</pre>
        ) : shown?.error ? (
          <pre className="kr-pre is-error">{shown.error}</pre>
        ) : shown?.body ? (
          <pre className="kr-pre" tabIndex={0}>
            {JSON.stringify(shown.body.result, null, 2)}
          </pre>
        ) : (
          <pre className="kr-pre kr-pre-empty">The result appears here.</pre>
        )}
      </div>
      <p className="kr-note">
        Names, addresses, phone numbers, WhatsApp ids, UPI ids and emails are masked before the result leaves the desk, the same way Kiro sees them. The orders,
        shops and amounts are synthetic demo data. These tools only read: none of them approves, edits or sends.
      </p>
    </div>
  )
}

function CopyBlock({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }
  return (
    <div className="kr-code">
      <pre tabIndex={0}>
        <code>{text}</code>
      </pre>
      <button type="button" className="btn btn-sm btn-quiet" onClick={copy}>
        {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

export default function Kiro() {
  const { agent, mcp } = manifest
  return (
    <div className="ld kr">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="ld-nav">
        <div className="ld-nav-in">
          <Link to="/" aria-label="ThokDesk home" className="ld-nav-brand">
            <Wordmark />
          </Link>
          <div className="ld-nav-cta">
            <Link to="/judge" className="btn btn-sm btn-ghost ld-nav-demo">
              Judges: start here
            </Link>
            <Link to="/console" className="btn btn-sm btn-primary">
              Open console
            </Link>
          </div>
        </div>
      </header>

      <main id="main">
        <section className="ld-section kr-hero" aria-labelledby="kr-title">
          <h1 id="kr-title">Built with Kiro</h1>
          <p>
            ThokDesk is developed with Kiro specs, steering, hooks, an MCP server and a custom agent. Everything on this page is read from the files in{' '}
            <GitLink path=".kiro" dir /> or from the live API.
          </p>
          <Counts />
          <p className="kr-note">Counts are computed from web/src/kiro/manifest.json, which scripts/kiro_manifest.py generates from the files and CI checks.</p>
        </section>

        <section className="ld-section" aria-labelledby="kr-flow">
          <h2 id="kr-flow" className="kr-h2">
            How we work with Kiro
          </h2>
          <Flow />
        </section>

        <section className="ld-section" aria-labelledby="kr-specs">
          <h2 id="kr-specs" className="kr-h2">
            Specs
          </h2>
          <p className="kr-lead">Each folder in .kiro/specs holds requirements, a design and a task list. Open a spec to read it.</p>
          <ul className="kr-specs">
            {manifest.specs.map((s) => (
              <SpecRow key={s.slug} spec={s} />
            ))}
          </ul>
        </section>

        <section className="ld-section" aria-labelledby="kr-steer">
          <h2 id="kr-steer" className="kr-h2">
            Steering and hooks
          </h2>
          <div className="kr-cards">
            {manifest.steering.map((s) => (
              <article key={s.file} className="kr-card">
                <h3 className="num">{s.name}</h3>
                <p className="kr-tag num">{inclusionLabel(s)}</p>
                <p>{s.description}</p>
                <GitLink path={s.file} />
              </article>
            ))}
            {manifest.hooks.map((h) => (
              <article key={`${h.file}:${h.name}`} className="kr-card kr-card-hook">
                <h3 className="num">{h.name}</h3>
                <p className="kr-tag num">
                  {h.when.event}
                  {h.when.pattern ? `: ${h.when.pattern}` : ''}
                </p>
                <p>{h.description}</p>
                <p className="kr-cmd num">{h.then.text}</p>
                <GitLink path={h.file} />
              </article>
            ))}
          </div>
        </section>

        <section className="ld-section" aria-labelledby="kr-play">
          <h2 id="kr-play" className="kr-h2">
            Ask the desk like Kiro does
          </h2>
          <p className="kr-lead">
            The {manifest.mcp_tools.length} tools of the read-only MCP server in <GitLink path="src/thokdesk/mcp_server.py" />. Run one against this desk.
          </p>
          <Playground />
        </section>

        <section className="ld-section" aria-labelledby="kr-agent">
          <h2 id="kr-agent" className="kr-h2">
            The custom agent
          </h2>
          <p className="kr-lead">
            <span className="num">{agent.name}</span>: {agent.description}
          </p>
          <div className="kr-cols">
            <div>
              <h4>Tools</h4>
              <ul className="kr-chips">
                {agent.tools.map((t) => (
                  <li key={t} className="num">
                    {t}
                  </li>
                ))}
              </ul>
              <h4>MCP server</h4>
              {mcp.map((m) => (
                <p key={m.name} className="kr-mcp">
                  <span className="num">{m.name}</span> starts with <code className="num">{m.command}</code>. Environment variables it reads:{' '}
                  <span className="num">{m.env_vars.join(', ') || 'none'}</span>.
                </p>
              ))}
            </div>
            <div>
              <h4>Run it</h4>
              {agent.run_command ? (
                <CopyBlock text={agent.run_command} />
              ) : (
                <p className="kr-missing">No kiro-cli command was found in README.md.</p>
              )}
              <p className="kr-note">
                Set OWNER_DASHBOARD_TOKEN to your own token. The command is copied from <GitLink path="README.md" />; the agent is defined in{' '}
                <GitLink path={agent.file} />.
              </p>
            </div>
          </div>
        </section>
      </main>

      <footer className="ld-foot">
        <div className="ld-foot-in">
          <Wordmark />
          <div className="ld-foot-text">
            <p>Shops, sellers and orders on these pages are synthetic demo data.</p>
          </div>
          <nav aria-label="Footer">
            <a href="/privacy">Privacy</a>
          </nav>
        </div>
      </footer>
    </div>
  )
}
