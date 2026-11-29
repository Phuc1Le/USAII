import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { apiFetch, login, register, SIGNED_OUT_EVENT } from '../src/api/client'

const fetchMock = vi.fn()
const signedOut = vi.fn()
beforeEach(() => {
  localStorage.clear()
  localStorage.setItem('zero-to-one:client-key', 'existing-guest')
  fetchMock.mockReset()
  signedOut.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  window.addEventListener(SIGNED_OUT_EVENT, signedOut)
})
afterEach(() => {
  window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
  vi.unstubAllGlobals()
})

it.each([false, true])('preserves the current identity after failed login (signed in: %s)', async (signedIn) => {
  if (signedIn) localStorage.setItem('zero-to-one:token', 'existing-token')
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Incorrect email or password' }), { status: 401 }))
  await expect(login('demo@example.com', 'wrong-password')).rejects.toThrow('Incorrect email or password')
  expect(localStorage.getItem('zero-to-one:client-key')).toBe('existing-guest')
  expect(localStorage.getItem('zero-to-one:token')).toBe(signedIn ? 'existing-token' : null)
  expect(signedOut).not.toHaveBeenCalled()
})

it('still clears an expired session on a protected request', async () => {
  localStorage.setItem('zero-to-one:token', 'expired-token')
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: 'Session expired' }), { status: 401 }))
  await expect(apiFetch('/projects')).rejects.toThrow('Session expired')
  expect(localStorage.getItem('zero-to-one:token')).toBeNull()
  expect(signedOut).toHaveBeenCalledOnce()
})

it('shows validation messages without echoing the submitted password', async () => {
  fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ detail: [
    { msg: 'Password must be at most 72 UTF-8 bytes', input: 'private-password' },
  ] }), { status: 422 }))
  await expect(register('demo@example.com', 'private-password')).rejects.toThrow(/^422: Password must be at most 72 UTF-8 bytes$/)
})
