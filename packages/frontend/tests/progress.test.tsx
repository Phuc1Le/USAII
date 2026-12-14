import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import ProjectDashboard from '../src/features/intake/components/ProjectDashboard'
import { apiFetch } from '../src/api/client'
import type { Project } from '../src/api'

vi.mock('../src/api/client', () => ({ apiFetch: vi.fn(), streamChat: vi.fn() }))
const api = vi.mocked(apiFetch)
beforeEach(() => {
  api.mockReset()
  sessionStorage.clear()
})
afterEach(cleanup)

const initial: Project = {
  id: '1', title: 'Project 1', category: 'Technology', description: 'Demo', idea: 'Demo', goal: 'MVP', status: 'active',
  steps: [{ id: '10', title: 'Build demo', description: 'Finish', order_index: 1, status: 'todo',
    intended_start: null, intended_end: null, depends_on: [],
    tasks: [{ id: '20', title: 'Last task', detail: '', status: 'todo', order_index: 0 }] }],
  milestones: [{ id: '30', title: 'Ready', step_id: '10', achieved_at: null }],
}

function dashboard(updated = vi.fn()) {
  return render(<ProjectDashboard projects={[initial]} selectedProject={initial}
    onSelectProject={vi.fn()} onBackHome={vi.fn()} onProjectsUpdated={updated} />)
}

async function openTasks() {
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  fireEvent.click(screen.getByText('Build demo'))
}

it('shows inclusive ranges from Day 1 and the selected duration even if work ends early', async () => {
  const saved = structuredClone(initial)
  saved.plan_start = '2026-12-29'
  saved.complete_in = 7
  saved.steps[0].intended_start = saved.plan_start
  saved.steps[0].intended_end = '2026-12-30'
  saved.steps.push({ ...saved.steps[0], id: '11', order_index: 2, intended_start: '2027-01-02', intended_end: '2027-01-02' })
  api.mockResolvedValue([saved])
  dashboard()
  expect(await screen.findByText('Days 1–2')).toBeTruthy()
  expect(screen.getByText('Day 5')).toBeTruthy()
  expect(screen.getByText('7 days')).toBeTruthy()
  expect(screen.queryByText(/milestones reached/i)).toBeNull()
})

it('uses the earliest dated step for older projects without a saved goal duration', async () => {
  const saved = structuredClone(initial)
  saved.steps[0].intended_start = '2026-12-30'
  saved.steps[0].intended_end = '2027-01-02'
  saved.steps.push({ ...saved.steps[0], id: '11', order_index: 2, intended_start: '2026-12-29', intended_end: '2026-12-29' })
  api.mockResolvedValue([saved])
  dashboard()
  expect(await screen.findByText('Days 2–5')).toBeTruthy()
  expect(screen.getByText('Day 1')).toBeTruthy()
  expect(screen.getByText('Scheduled span')).toBeTruthy()
  expect(screen.getByText('5 days')).toBeTruthy()
})

it('reloads saved progress instead of restoring the stale incoming snapshot', async () => {
  const saved = structuredClone(initial)
  saved.steps[0].tasks[0].status = 'done'
  saved.milestones[0].achieved_at = '2026-11-02T12:00:00'
  api.mockResolvedValue([saved])
  const updated = vi.fn()
  const view = dashboard(updated)
  await openTasks()
  expect(screen.getByRole('checkbox', { name: 'Last task' }).getAttribute('aria-checked')).toBe('true')
  expect(screen.queryByRole('button', { name: /milestone achieved/ })).toBeNull()
  expect(updated).toHaveBeenCalledWith([saved])
  view.unmount()
  dashboard()
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  expect(screen.getByRole('checkbox').getAttribute('aria-checked')).toBe('true')
})

it('uses one write and saved server state for tasks and steps', async () => {
  const saved = structuredClone(initial)
  api.mockImplementation(async (path, options) => {
    if (options?.method === 'PATCH') {
      if (path === '/tasks/20') {
        saved.steps[0].tasks[0].status = 'done'
        saved.milestones[0].achieved_at = '2026-11-02T12:00:00'
      } else if (path === '/steps/10') saved.steps[0].status = 'done'
      else throw new Error('Unexpected write')
      return {}
    }
    return [structuredClone(saved)]
  })
  dashboard()
  await openTasks()
  fireEvent.click(screen.getByRole('checkbox'))
  await waitFor(() => expect(screen.getByRole('checkbox').getAttribute('aria-checked')).toBe('true'))
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  expect(api.mock.calls.filter(([, o]) => o?.method === 'PATCH').map(([p]) => p)).toEqual(['/tasks/20'])
  fireEvent.click(screen.getByText('Mark step as complete'))
  await waitFor(() => expect(screen.queryByText('Mark step as complete')).toBeNull())
  expect(screen.queryByRole('button', { name: /milestone achieved/ })).toBeNull()
  expect(api.mock.calls.filter(([, o]) => o?.method === 'PATCH').map(([p]) => p))
    .toEqual(['/tasks/20', '/steps/10'])
})

it('does not pretend a failed save succeeded; refresh recovers without replaying the write', async () => {
  api.mockImplementation(async (_path, options) => {
    if (options?.method === 'PATCH') throw new Error('Save failed')
    return [structuredClone(initial)]
  })
  dashboard()
  await openTasks()
  fireEvent.click(screen.getByRole('checkbox'))
  expect((await screen.findByRole('alert')).textContent).toContain('Save failed')
  expect(screen.getByRole('checkbox').getAttribute('aria-checked')).toBe('false')
  fireEvent.click(screen.getByText('Refresh progress'))
  await waitFor(() => expect(screen.queryByRole('alert')).toBeNull())
  expect(api.mock.calls.filter(([, o]) => o?.method === 'PATCH')).toHaveLength(1)
})


it('updates a step marker without a milestone and opens the next step after saving', async () => {
  const saved = structuredClone(initial)
  saved.milestones = []
  saved.steps[0].tasks[0].status = 'done'
  saved.steps.push({ ...structuredClone(saved.steps[0]), id: '11', title: 'Test demo', order_index: 2,
    depends_on: ['10'], tasks: [{ id: '21', title: 'Run checks', detail: '', status: 'todo', order_index: 0 }] })
  api.mockImplementation(async (_path, options) => {
    if (options?.method === 'PATCH') { saved.steps[0].status = 'done'; return {} }
    return [structuredClone(saved)]
  })
  dashboard()
  await openTasks()
  fireEvent.click(screen.getByRole('button', { name: 'Mark step as complete' }))
  const marker = await screen.findByRole('button', { name: 'Open step 1: Build demo (complete)' })
  expect(marker.className).toContain('complete')
  expect(await screen.findByRole('checkbox', { name: 'Run checks' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Open step 2: Test demo' }).getAttribute('aria-expanded')).toBe('true')
})

it('allows opening a later step from the timeline without completing its prerequisite', async () => {
  const saved = structuredClone(initial)
  saved.steps.push({ ...structuredClone(saved.steps[0]), id: '11', title: 'Test demo', order_index: 2,
    depends_on: ['10'], tasks: [{ id: '21', title: 'Run checks', detail: '', status: 'todo', order_index: 0 }] })
  api.mockResolvedValue([saved])
  dashboard()
  fireEvent.click(await screen.findByRole('button', { name: 'Open step 2: Test demo' }))
  expect(await screen.findByRole('checkbox', { name: 'Run checks' })).toBeTruthy()
  expect(api.mock.calls.filter(([, options]) => options?.method === 'PATCH')).toHaveLength(0)
})

it('opens a dependent card directly, remembers it on refresh, and respects closing it', async () => {
  const saved = structuredClone(initial)
  saved.steps.push({ ...saved.steps[0], id: '11', title: 'Test demo', order_index: 2,
    depends_on: ['10'], tasks: [{ id: '21', title: 'Run checks', detail: '', status: 'todo', order_index: 0 }] })
  api.mockResolvedValue([saved])
  const first = dashboard()
  fireEvent.click(await screen.findByRole('button', { name: /Test demo.*View tasks/ }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByText('Dependency pending')).toBeNull()
  expect(screen.getByRole('checkbox', { name: 'Run checks' })).toBeTruthy()
  first.unmount()

  const second = dashboard()
  expect(await screen.findByRole('checkbox', { name: 'Run checks' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /Test demo.*Hide tasks/ }))
  second.unmount()

  dashboard()
  expect(await screen.findByRole('button', { name: /Test demo.*View tasks/ })).toBeTruthy()
  expect(screen.queryByRole('checkbox')).toBeNull()
  expect(api.mock.calls.every(([path]) => path === '/projects')).toBe(true)
})

it('restores each project independently and scrolls the roadmap to the saved card', async () => {
  const saved = structuredClone(initial)
  for (const n of [2, 3, 4]) {
    saved.steps.push({ ...saved.steps[0], id: String(9 + n), title: `Phase ${n}`, order_index: n })
  }
  const other = { ...initial, id: '2', steps: [{ ...initial.steps[0], id: '40', title: 'Other work' }] }
  api.mockResolvedValue([saved, other])
  const first = dashboard()
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  fireEvent.click(screen.getByRole('button', { name: 'Next steps' }))
  fireEvent.click(screen.getByRole('button', { name: 'Open step 4: Phase 4' }))
  first.unmount()

  const second = render(<ProjectDashboard projects={[saved, other]} selectedProject={other}
    onSelectProject={vi.fn()} onBackHome={vi.fn()} />)
  await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  expect(screen.queryByRole('checkbox')).toBeNull()
  fireEvent.click(screen.getByText('Other work'))
  second.unmount()

  dashboard()
  expect(await screen.findByRole('button', { name: 'Open step 4: Phase 4', expanded: true })).toBeTruthy()
  expect(screen.getByRole('region', { name: 'Tasks for Phase 4' })).toBeTruthy()
})
