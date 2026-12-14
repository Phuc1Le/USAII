import { afterEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import ChatPanel from '../src/features/intake/components/ChatPanel'
import { apiFetch, streamChat } from '../src/api/client'

vi.mock('../src/api/client', () => ({ apiFetch: vi.fn(), streamChat: vi.fn() }))
afterEach(() => { cleanup(); vi.clearAllMocks() })

const step = { id: 's', title: 'Scope', description: '', status: 'todo' as const, order_index: 1, intended_start: null, intended_end: null, depends_on: [], tasks: [] }

it('reuses the request ID when retrying a lost reply', async () => {
  Element.prototype.scrollIntoView = vi.fn()
  vi.mocked(apiFetch).mockResolvedValue({ id: 'retry-session', messages: [{ role: 'assistant', content: 'Ready' }] })
  vi.mocked(streamChat).mockRejectedValueOnce(new Error('Connection lost'))
    .mockImplementationOnce(async (_id, opts) => { opts.onToken('Recovered') })
  render(<ChatPanel projectId="p" step={step} onClose={vi.fn()} />)
  await screen.findByText('Ready')
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Hello' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Retry unanswered message' }))
  await screen.findByText('Recovered')
  const calls = vi.mocked(streamChat).mock.calls
  expect(calls[0][1].requestId).toBeTruthy()
  expect(calls[1][1].requestId).toBe(calls[0][1].requestId)
  expect(calls[1][1].content).toBe('Hello')
  expect(screen.getAllByText('Hello')).toHaveLength(1)
})

it('waits for a real first question and keeps its stream alive when tasks update', async () => {
  Element.prototype.scrollIntoView = vi.fn()
  vi.mocked(apiFetch).mockResolvedValue({ id: 'fresh-session', messages: [] })
  let options: Parameters<typeof streamChat>[1] | undefined
  let finish: () => void = () => {}
  vi.mocked(streamChat).mockImplementation((_id, opts) => {
    options = opts
    return new Promise<void>((resolve) => { finish = resolve })
  })
  const props = { projectId: 'p', step, onClose: vi.fn() }
  const view = render(<ChatPanel {...props} />)
  await screen.findByText('Ask for help with this step.')
  expect(streamChat).not.toHaveBeenCalled()
  expect(screen.getAllByRole('button').map(button => button.textContent)).toEqual(['Close', 'Send'])
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'How do I get started?' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  await waitFor(() => expect(streamChat).toHaveBeenCalledOnce())
  expect(options?.content).toBe('How do I get started?')
  view.rerender(<ChatPanel {...props} step={{ ...step, tasks: [{ id: 't', title: 'New task', detail: '', status: 'todo', order_index: 1 }] }} />)
  expect(options?.signal?.aborted).toBe(false)
  expect(apiFetch).toHaveBeenCalledOnce()
  await act(async () => { options?.onToken('Opening answer'); finish() })
  expect(screen.getByText('Opening answer')).toBeTruthy()
})

it('offers explicit recovery for a saved opening message without a reply', async () => {
  vi.mocked(apiFetch).mockResolvedValue({ id: 'unanswered', messages: [{ role: 'user', content: 'Help with this step' }] })
  vi.mocked(streamChat).mockImplementation(async (_id, opts) => { opts.onToken('Recovered answer') })
  render(<ChatPanel projectId="p" step={step} onClose={vi.fn()} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Retry unanswered message' }))
  await screen.findByText('Recovered answer')
  expect(streamChat).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: 'Retry unanswered message' })).toBeNull()
})

it('tracks repeated tool calls separately and ends pending activity on interruption', async () => {
  Element.prototype.scrollIntoView = vi.fn()
  vi.mocked(apiFetch).mockResolvedValue({ id: 'session', messages: [{ role: 'assistant', content: 'Ready' }] })
  let options: Parameters<typeof streamChat>[1] | undefined
  let rejectRun: (error: Error) => void = () => {}
  vi.mocked(streamChat).mockImplementation((_id, opts) => {
    options = opts
    return new Promise((_resolve, reject) => { rejectRun = reject })
  })
  render(<ChatPanel projectId="p" step={step} onClose={vi.fn()} />)
  await screen.findByText('Ready')
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Search' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  act(() => {
    options?.onToolEvent?.({ type: 'tool_start', call_id: 'a', name: 'web_search' })
    options?.onToolEvent?.({ type: 'tool_start', call_id: 'b', name: 'web_search' })
    options?.onToolEvent?.({ type: 'tool_end', call_id: 'a', name: 'web_search', status: 'error' })
  })
  expect(screen.getAllByText('Web search')).toHaveLength(2)
  expect(screen.getByText('Failed')).toBeTruthy()
  expect(screen.getByText('Running…')).toBeTruthy()
  await act(async () => { rejectRun(new Error('Connection lost')) })
  expect(screen.getByText('Completion not confirmed')).toBeTruthy()
  expect(screen.queryByText('Running…')).toBeNull()
  expect(screen.getByRole('alert').textContent).toContain('Connection lost')
})
