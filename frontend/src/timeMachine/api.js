import { API } from '../config'
import { getDemoMode, getToken, isAuthenticated, removeToken } from '../auth'

const GUEST_KEY = 'stockGameHistoricalGuest'
export const historicalPath = '/historical-games'
export const guestCredential = () => localStorage.getItem(GUEST_KEY)

export function historicalIdentity() {
  if (isAuthenticated() && !getDemoMode()) return 'account'
  return guestCredential() ? 'guest' : null
}

export async function historicalRequest(path, { body, signal, method, scope, key } = {}) {
  const headers = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (key) headers['Idempotency-Key'] = key

  const identity = historicalIdentity()
  const token = getToken()
  // Only the account token was sent, so a 401 can only be about that token.
  const accountOnly = scope === 'private' && identity === 'account'
  if (accountOnly || scope === 'claim') {
    headers.Authorization = `Bearer ${token}`
  }
  if ((scope === 'private' && identity === 'guest') || scope === 'claim') {
    headers['X-Historical-Guest'] = guestCredential()
  }
  const response = await fetch(`${API}${path}`, {
    method: method || (body !== undefined ? 'POST' : 'GET'),
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
  if (response.status === 204) return null
  // Same rule as apiFetch: a rejected account token is dropped and the player
  // signs in again, unless another tab already replaced it.
  if (response.status === 401 && accountOnly && getToken() === token) {
    removeToken()
    window.location.href = '/login'
  }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : 'Request unavailable')
    error.status = response.status
    throw error
  }
  return data
}

export async function startHistoricalGame(body) {
  const start = async () => {
    if (!historicalIdentity()) {
      const { credential } = await historicalRequest(`${historicalPath}/guest`, { method: 'POST' })
      localStorage.setItem(GUEST_KEY, credential)
    }
    return historicalRequest(historicalPath, { body, scope: 'private' })
  }
  if (historicalIdentity()) return start()
  if (navigator.locks) return navigator.locks.request(GUEST_KEY, start)
  throw new Error('This browser cannot safely create a shared guest save. Sign in to start.')
}

export async function transferHistoricalGames() {
  await historicalRequest(`${historicalPath}/claim`, { method: 'POST', scope: 'claim' })
  localStorage.removeItem(GUEST_KEY)
}
