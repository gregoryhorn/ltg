export type LtgKind = 'model' | 'search' | 'extract'
export interface LtgInput {
  toolName: string
  args?: unknown
  result?: unknown
  isError?: boolean
  interrupted?: boolean
  timestamp?: number
  completedAt?: number
}

type Source = { title: string; url?: string; source?: string; snippet?: string }
export interface LtgActivity {
  kind: LtgKind
  title: string
  status: 'running' | 'pending' | 'ready' | 'complete' | 'failed' | 'interrupted' | 'unknown'
  durationMs?: number
  reason?: string
  query?: string
  host?: string
  model?: string
  results?: Source[]
  page?: Source
  truncated?: boolean
}

const tools: Readonly<Record<string, LtgKind>> = {
  mcp__ltg__model_switcher: 'model', mcp__ltg__web_search: 'search', mcp__ltg__web_extract: 'extract'
}
const titles = { model: 'Model switcher', search: 'Web search', extract: 'Web extract' }
const record = (value: unknown): Record<string, unknown> | undefined =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : undefined
const text = (value: unknown, limit = 240): string | undefined =>
  typeof value === 'string' ? value.trim().slice(0, limit) || undefined : undefined
function json(value: unknown): unknown {
  if (typeof value !== 'string') return value
  if (value.length > 512_000) return undefined
  try { return JSON.parse(value) } catch { return undefined }
}

function resolve(toolName: string, args: unknown) {
  const wrapper = record(json(args))
  const bridge = toolName === 'tool_call' || toolName === 'tool_calls'
  // Deferred local calls are split into single entries before execution.
  // Never attribute a multi-tool result to just one entry.
  const calls = bridge ? json(wrapper?.calls) : undefined
  const entry = calls === undefined ? wrapper : Array.isArray(calls) ? (calls.length === 1 ? record(calls[0]) : undefined) : record(calls)
  const bridgedName = bridge ? text(entry?.name) : undefined
  const name = (bridgedName ?? toolName).replaceAll('-', '_')
  return { kind: Object.hasOwn(tools, name) ? tools[name] : null, name, args: bridgedName ? entry?.arguments : args }
}

export function ltgKind(toolName: string, args?: unknown): LtgKind | null {
  return resolve(toolName, args).kind
}

// Hermes may retain either the parsed payload or a wrapper around MCP text.
function payload(value: unknown, depth = 0): Record<string, unknown> | undefined {
  if (depth > 5) return undefined
  const data = record(json(value))
  if (!data) return undefined
  if (Array.isArray(data.content)) {
    const item = data.content.map(record).find(block => block?.type === 'text')
    const body = payload(item?.text, depth + 1)
    return data.isError === true ? { ...body, ok: false } : body
  }
  if ('result' in data && !('ok' in data) && !('results' in data) && !('text' in data)) {
    const body = payload(data.result, depth + 1)
    return data.isError === true ? { ...body, ok: false } : body
  }
  return data
}

// Web replies are persisted with an untrusted-result wrapper. Match the
// source to the call and read only the delimited JSON, never the notice.
function transcriptPayload(value: unknown, toolName: string) {
  if (typeof value !== 'string' || !value.startsWith('<untrusted_tool_result ')) return payload(value)
  if (value.length > 512_000) return undefined
  const opening = /^<untrusted_tool_result source="([a-zA-Z0-9_-]+)">\r?\n/.exec(value)
  if (!opening || opening[1].replaceAll('-', '_') !== toolName) return undefined
  const separator = /\r?\n\r?\n/.exec(value.slice(opening[0].length))
  const end = /\r?\n<\/untrusted_tool_result>\s*$/.exec(value)
  if (!separator || !end) return undefined
  return payload(value.slice(opening[0].length + separator.index + separator[0].length, end.index))
}

function source(title: string | undefined, address: unknown, snippet?: string): Source | undefined {
  let url: URL | undefined
  if (typeof address === 'string' && address.length <= 2048 && /^https?:\/\//i.test(address) && !/[\s\\]/.test(address)) {
    try {
      const candidate = new URL(address)
      if (!candidate.username && !candidate.password && candidate.hostname) url = candidate
    } catch { /* keep as plain text */ }
  }
  const label = title ?? url?.hostname
  if (!label) return undefined
  return { title: label, ...(url ? { url: url.href, source: url.hostname } : {}), ...(snippet ? { snippet } : {}) }
}

export function ltgActivity(input: LtgInput, running: boolean): LtgActivity | null {
  const call = resolve(input.toolName, input.args)
  if (!call.kind) return null
  const kind = call.kind
  const args = record(json(call.args))
  const card: LtgActivity = { kind, title: titles[kind], status: 'unknown' }
  if (kind === 'search') card.query = text(args?.query)
  if (kind === 'model') {
    card.model = text(args?.model)
    card.host = text(args?.host)
  }
  if (input.timestamp !== undefined && input.completedAt !== undefined) {
    const ms = (input.completedAt - input.timestamp) * 1000
    if (Number.isFinite(ms) && ms >= 0) card.durationMs = ms
  }
  if (input.interrupted) return { ...card, status: 'interrupted' }
  if (running && input.result === undefined && input.completedAt === undefined && !input.isError) {
    return { ...card, status: 'running' }
  }
  const data = transcriptPayload(input.result, call.name)
  const reason = text(data?.reason) ?? text(data?.error)
  if (kind === 'model' && data) {
    card.host = text(data.host) ?? card.host
    card.model = text(data.model) ?? card.model
    if (!input.isError && (data.pending === true || data.status === 'pending')) return { ...card, status: 'pending', reason }
    if (data.outcome_unknown === true || data.status === 'unknown') return { ...card, status: 'unknown', reason }
  }
  if (input.isError || data?.ok === false || reason) return { ...card, status: 'failed', reason }
  if (!data) return null
  if (kind === 'search' && Array.isArray(data.results)) {
    const results = data.results.slice(0, 20).flatMap(row => {
      const entry = record(row)
      const hit = source(text(entry?.title), entry?.url, text(entry?.content ?? entry?.snippet, 300))
      return hit ? [hit] : []
    })
    return { ...card, status: 'complete', results }
  }
  if (kind === 'extract') {
    const excerpt = text(data.text, 360)
    if (!excerpt) return null
    const heading = typeof data.text === 'string' ? /^\s*#\s+([^\n]+)/.exec(data.text.slice(0, 500))?.[1] : undefined
    const page = source(text(data.title) ?? text(heading), data.url, excerpt) ?? { title: 'Extracted page', snippet: excerpt }
    return { ...card, status: 'complete', page, truncated: data.truncated === true }
  }
  if (kind === 'model') {
    const action = text(data.action ?? args?.action)
    const loaded = Array.isArray(data.loaded) && card.model !== undefined && data.loaded.includes(card.model)
    // A model list or successful unload is not evidence of readiness.
    const confirmed = data.ready === true || (data.ready !== false && data.ok === true && loaded &&
      (action === 'switch' || action === 'load' || action === 'verify'))
    if (confirmed) return { ...card, status: 'ready' }
    if (data.ready === false) return { ...card, status: 'unknown', reason: 'The result did not confirm model readiness.' }
    if (data.ok === true) return { ...card, status: 'complete' }
  }
  return null
}
