import { afterEach, expect, it, vi } from 'vitest'
import { streamChat } from '../src/api/client'

afterEach(() => vi.unstubAllGlobals())

it('routes fragmented tool events separately from answer text and decisions', async () => {
  const start = { type: 'tool_start', call_id: 'a', name: 'web_search' }
  const end = { type: 'tool_end', call_id: 'a', name: 'web_search', status: 'error', code: 'timeout' }
  const body = [start, end, { content: 'Search unavailable.' }, { decision: true }]
    .map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: [DONE]\n\n'
  const encoder = new TextEncoder()
  const stream = new ReadableStream({ start(controller) {
    for (let i = 0; i < body.length; i += 7) controller.enqueue(encoder.encode(body.slice(i, i + 7)))
    controller.close()
  } })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(stream)))
  const onToolEvent = vi.fn(), onToken = vi.fn(), onDecision = vi.fn()
  await streamChat('1', { content: 'hello', onToken, onDecision, onToolEvent })
  expect(onToolEvent.mock.calls).toEqual([[start], [end]])
  expect(onToken.mock.calls).toEqual([['Search unavailable.']])
  expect(onDecision).toHaveBeenCalledOnce()
})

it.each([
  ['data: {"error":"Quota exhausted"}\n\n', 'Quota exhausted'],
  ['data: {"content":"partial"}\n\n', 'interrupted'],
])('rejects failed or incomplete streams', async (body, message) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body)))
  await expect(streamChat('1', { content: 'hello', onToken: vi.fn() })).rejects.toThrow(message)
})

it('delivers content and requires the completion marker', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('data: {"content":"Hello"}\n\ndata: [DONE]\n\n')))
  const onToken = vi.fn()
  await streamChat('1', { content: 'hello', onToken })
  expect(onToken).toHaveBeenCalledWith('Hello')
})
