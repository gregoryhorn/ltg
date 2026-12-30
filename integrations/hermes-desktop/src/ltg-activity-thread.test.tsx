import type { ThreadMessage } from '@assistant-ui/react'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { renderMessageStream } from '@/app/session/hooks/use-message-stream/test-harness'
import { assistantMessage, stubThreadEnvironment, stubThreadViewportSize, ThreadRuntime } from '@/components/assistant-ui/test-utils'
import { Thread } from '@/components/assistant-ui/thread'
import { toRuntimeMessage } from '@/lib/chat-runtime'
import { setShowToolActivityFromConfig } from '@/store/tool-activity'
import { setToolViewMode } from '@/store/tool-view'

stubThreadEnvironment()
stubThreadViewportSize()

const search = { results: ['First', 'Second', 'Third'].map(title => ({ title, url: `https://example.org/${title}` })) }
const extract = (slug: string) => ({ ok: true, title: slug, text: `Preview for ${slug}`, url: `https://example.org/${slug}` })

function call(id: string, name: string, args: Record<string, unknown>, result?: unknown) {
  return { type: 'tool-call', toolCallId: id, toolName: name, args, argsText: JSON.stringify(args), result } as const
}

function renderParts(content: unknown[]) {
  const message = { ...assistantMessage(), content } as ThreadMessage
  return render(<ThreadRuntime messages={[message]}><Thread /></ThreadRuntime>)
}

beforeEach(() => {
  setToolViewMode('product')
  setShowToolActivityFromConfig(undefined)
})
afterEach(() => {
  cleanup()
  setToolViewMode('product')
  setShowToolActivityFromConfig(undefined)
})

describe('inline LTG in the transcript', () => {
  it('keeps result order, groups only adjacent extracts and restores stock technical rendering', async () => {
    const { container } = renderParts([
      call('1', 'mcp__ltg__web_search', { query: 'sample query' }, { ok: true, ...search }),
      call('2', 'mcp__ltg__web_extract', {}, extract('alpha')),
      call('3', 'mcp__ltg__web_extract', {}, extract('beta')),
      call('4', 'read_file', { path: '/example' }, { content: 'unrelated' }),
      call('5', 'tool_call', {
        calls: [{ name: 'mcp__ltg__web_extract', arguments: { url: 'https://example.org/gamma' } }],
        hermes_tool_labels: [{ kind: 'mcp', app: 'ltg', name: 'mcp__ltg__web_extract', text: 'Ltg · web extract' }]
      }, extract('gamma')),
      call('6', 'mcp__elsewhere__web_search', {}, { ok: true, ...search }),
      { type: 'text', text: 'Transcript end' }
    ])
    const first = await screen.findByRole('link', { name: 'First' })
    expect(first.getAttribute('href')).toBe('https://example.org/First')
    expect(screen.getByText('3 results · 2 shown')).toBeTruthy()
    const more = screen.getByText('Show 1 more')
    expect(more).toBeTruthy()
    fireEvent.click(more!)
    const groups = [...container.querySelectorAll('summary')].filter(summary => /2 (pages|extract)/i.test(summary.textContent ?? ''))
    expect(groups).toHaveLength(1)
    fireEvent.click(groups[0])
    expect(screen.getByText('Preview for alpha')).toBeTruthy()
    expect(screen.getByText('Preview for beta')).toBeTruthy()
    expect(groups[0].parentElement?.textContent).not.toContain('gamma')
    expect(screen.getByRole('link', { name: 'gamma' }).getAttribute('href')).toBe('https://example.org/gamma')
    act(() => setToolViewMode('technical'))
    expect(screen.queryByRole('link', { name: 'First' })).toBeNull()
    const stockSummary = container.querySelector('[data-tool-summary] button')
    expect(stockSummary).toBeTruthy()
    fireEvent.click(stockSummary!)
    expect(container.querySelectorAll('[data-tool-row]').length).toBeGreaterThan(0)
  })

  it('uses the actual live completion payload and keeps successful cards out of answer-only mode', async () => {
    const id = 'ltg-session'
    const stream = renderMessageStream(id)
    act(() => {
      stream.handleEvent({ type: 'message.start', session_id: id, payload: {} })
      stream.handleEvent({ type: 'tool.complete', session_id: id,
        payload: { tool_id: 'web1', name: 'mcp__ltg__web_search', args: { query: 'from completion' },
          result: JSON.stringify({ ok: true, ...search }) } })
      stream.handleEvent({ type: 'message.complete', session_id: id, payload: { text: 'User-facing reply' } })
    })
    render(<ThreadRuntime messages={stream.state(id).messages.map(toRuntimeMessage)}><Thread /></ThreadRuntime>)
    expect(await screen.findByRole('link', { name: 'First' })).toBeTruthy()
    act(() => setShowToolActivityFromConfig('off'))
    expect(screen.queryByRole('link', { name: 'First' })).toBeNull()
    expect(await screen.findByText('User-facing reply')).toBeTruthy()
  })
})
