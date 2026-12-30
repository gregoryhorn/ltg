import { expect, it } from 'vitest'
import { ltgActivity, ltgKind } from './ltg-activity-model'

it('only claims LTG tool names and their bridged forms', () => {
  expect(ltgKind('web_search')).toBeNull()
  expect(ltgKind('mcp__other__web_search')).toBeNull()
  expect(ltgKind('tool_call', { name: 'mcp__ltg__web-extract', arguments: {} })).toBe('extract')
})

it('renders a deferred LTG result and leaves mixed batches and mismatched sources alone', () => {
  const name = 'mcp__ltg__web_extract'
  const entry = { name, arguments: { url: 'https://example.org/' } }
  const call = { toolName: 'tool_call', args: { calls: [entry] } }
  const json = JSON.stringify({ result: JSON.stringify({ url: entry.arguments.url, text: 'Example' }) })
  const wrapped = (source: string) => `<untrusted_tool_result source="${source}">\nNotice\n\n${json}\n</untrusted_tool_result>`
  expect(ltgActivity({ ...call, result: wrapped(name) }, false)?.page?.snippet).toBe('Example')
  expect(ltgActivity({ ...call, result: wrapped('mcp__other__web_extract') }, false)).toBeNull()
  expect(ltgActivity({ ...call, result: wrapped(name).slice(0, -10) }, false)).toBeNull()
  expect(ltgKind('tool_call', { calls: [entry, { name: 'read_file' }] })).toBeNull()
})

it('reports a settled result even while the turn runs, and never treats missing evidence as success', () => {
  const model = { toolName: 'mcp__ltg__model_switcher', args: { host: 'local', model: 'sample', action: 'switch' } }
  const result = JSON.stringify({ content: [{ type: 'text', text: JSON.stringify({ ok: true, loaded: ['sample'] }) }] })
  expect(ltgActivity({ ...model, result, timestamp: 1, completedAt: 2.5 }, true)).toMatchObject({ status: 'ready', durationMs: 1500 })
  expect(ltgActivity({ ...model, args: { ...model.args, action: 'unload' }, result }, false)?.status).toBe('complete')
  expect(ltgActivity(model, true)?.status).toBe('running')
  expect(ltgActivity({ ...model, result: { pending: true } }, true)?.status).toBe('pending')
  expect(ltgActivity({ ...model, result: { ok: false, error: 'Timed out' } }, true)).toMatchObject({ status: 'failed', reason: 'Timed out' })
  expect(ltgActivity({ ...model, interrupted: true }, false)?.status).toBe('interrupted')
  expect(ltgActivity({ ...model, completedAt: 4 }, false)).toBeNull()
  expect(ltgActivity({ ...model, result: '{bad' }, false)).toBeNull()
})

it('only links safe sources and preserves an empty successful search', () => {
  const search = { toolName: 'mcp__ltg__web_search' }
  const result = { ok: true, results: [{ title: '<img src=x>', url: 'javascript:alert(1)' }, { title: 'Credentials', url: 'https://a:b@example.org' }, { title: 'Good', url: 'https://example.org/path' }] }
  expect(ltgActivity({ ...search, result }, false)?.results).toEqual([
    { title: '<img src=x>' }, { title: 'Credentials' }, { title: 'Good', url: 'https://example.org/path', source: 'example.org' }
  ])
  expect(ltgActivity({ ...search, result: { ok: true, results: [] } }, false)).toMatchObject({ status: 'complete', results: [] })
})
