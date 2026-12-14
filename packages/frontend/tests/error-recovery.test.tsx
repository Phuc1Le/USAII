import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import IntakeFlow from '../src/features/intake/IntakeFlow'
import ProjectDashboard from '../src/features/intake/components/ProjectDashboard'
import { apiFetch } from '../src/api/client'
import type { Project } from '../src/api'

vi.mock('../src/api/client', () => ({ apiFetch: vi.fn(), streamChat: vi.fn() }))
const api = vi.mocked(apiFetch)
const goal = { title: 'Prototype', description: 'Build a prototype', complete_in: 7 }

beforeEach(() => {
  api.mockReset()
  sessionStorage.clear()
})
afterEach(cleanup)

function startIntake() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <IntakeFlow onProjectCreated={vi.fn()} />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByRole('button', { name: /Start a project/ }))
  fireEvent.change(screen.getByPlaceholderText('Type a category'), { target: { value: 'Technology' } })
  fireEvent.click(screen.getByText('Continue'))
  fireEvent.change(screen.getByPlaceholderText('Type what you want to build'), { target: { value: 'Study app' } })
  fireEvent.click(screen.getByText('Continue'))
  fireEvent.change(screen.getByPlaceholderText('What do you want to build, who is it for, and what should it achieve?'), {
    target: { value: 'A study planner for students' },
  })
  fireEvent.click(screen.getByText('Submit idea'))
}

describe('goal recovery', () => {
  it.each([false, true])('retries the exact goal request (clarification: %s)', async (clarify) => {
    api.mockResolvedValueOnce({
      clarity_score: clarify ? 0.4 : 0.9,
      needs_clarification: clarify,
      clarifying_questions: clarify ? [{ question: 'Who is it for?' }] : [],
    })
    if (clarify) api.mockResolvedValueOnce({
      clarity_score: 0.9, needs_clarification: false, clarifying_questions: [],
      enriched_idea: 'A study planner for university students',
    })
    api.mockRejectedValueOnce(new Error('502: AI unavailable'))
    api.mockResolvedValueOnce({ goals: [goal] })
    startIntake()
    if (clarify) {
      fireEvent.change(await screen.findByPlaceholderText('Add a quick answer, or skip this question.'), {
        target: { value: 'University students' },
      })
      fireEvent.click(screen.getByText('Next'))
    }
    expect((await screen.findByRole('alert')).textContent).toContain('AI unavailable')
    const failed = api.mock.calls.filter(([path]) => path === '/projects/goals')[0]
    fireEvent.click(screen.getByText('Retry goals'))
    await screen.findByText('Prototype')
    const requests = api.mock.calls.filter(([path]) => path === '/projects/goals')
    expect(requests).toHaveLength(2)
    expect(requests[1]).toEqual(failed)
    expect(JSON.parse(String(requests[1][1]?.body)).idea).toBe(
      clarify ? 'A study planner for university students' : 'A study planner for students',
    )
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('treats an empty goals response as recoverable and preserves the idea on Back', async () => {
    api.mockResolvedValueOnce({ clarity_score: 0.9, needs_clarification: false, clarifying_questions: [] })
    api.mockResolvedValueOnce({ goals: [] })
    startIntake()
    expect((await screen.findByRole('alert')).textContent).toContain('No goals were returned')
    fireEvent.click(screen.getByText('Back'))
    expect((screen.getByPlaceholderText('What do you want to build, who is it for, and what should it achieve?') as HTMLTextAreaElement).value)
      .toBe('A study planner for students')
  })
})

const project: Project = {
  id: '1', title: 'Project 1', category: 'Technology', description: 'Study app',
  idea: 'Study planner', goal: 'Prototype', status: 'active', milestones: [],
  steps: [{ id: '10', title: 'Define scope', description: 'Choose features', order_index: 1,
    status: 'todo', intended_start: null, intended_end: null, depends_on: [], tasks: [] }],
}

function dashboard() {
  render(<ProjectDashboard projects={[project]} selectedProject={project}
    onSelectProject={vi.fn()} onBackHome={vi.fn()} />)
  fireEvent.click(screen.getByText('Define scope'))
}

it('shows task errors and retries without caching the failure as an empty result', async () => {
  const tasks = vi.fn().mockRejectedValueOnce(new Error('502: Task service unavailable'))
    .mockResolvedValueOnce([{ id: '20', title: 'Pick features', detail: '', status: 'todo', order_index: 0 }])
  api.mockImplementation(async (path) => path === '/projects' ? [project] : tasks())
  dashboard()
  expect((await screen.findByRole('alert')).textContent).toContain('Task service unavailable')
  expect(screen.queryByText('No tasks yet for this step.')).toBeNull()
  expect(tasks).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText('Retry tasks'))
  await screen.findByText('Pick features')
  expect(tasks).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('alert')).toBeNull()
  // Collapse and reopen: successful results stay cached.
  fireEvent.click(screen.getByRole('button', { name: /Define scope.*tasks/ }))
  fireEvent.click(screen.getByRole('button', { name: /Define scope.*tasks/ }))
  await waitFor(() => expect(screen.getByText('Pick features')).toBeTruthy())
  expect(tasks).toHaveBeenCalledTimes(2)
})

it('keeps a successful empty task result distinct from an error', async () => {
  api.mockImplementation(async (path) => path === '/projects' ? [project] : [])
  dashboard()
  await screen.findByText('No tasks yet for this step.')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText('Retry tasks')).toBeNull()
})
