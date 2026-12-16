import { API } from '../config'
import { getDemoMode, getToken, isAuthenticated, removeToken } from '../auth'

const GUEST_KEY = 'stockGameHistoricalGuest'
// The server deletes guests that own no game after a while. This is its answer
// to a credential it no longer knows, so there is nothing saved to lose.
const UNKNOWN_GUEST = 'Invalid guest credential'
const isUnknownGuest = (error) => error.status === 401 && error.message === UNKNOWN_GUEST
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

function forgetGuest(credential) {
  // Another tab may already have stored a new one.
  if (guestCredential() === credential) localStorage.removeItem(GUEST_KEY)
}

export async function startHistoricalGame(body) {
  const start = async () => {
    if (!historicalIdentity()) {
      const { credential } = await historicalRequest(`${historicalPath}/guest`, { method: 'POST' })
      localStorage.setItem(GUEST_KEY, credential)
    }
    return historicalRequest(historicalPath, { body, scope: 'private' })
  }
  const startAsNewGuest = () => {
    if (navigator.locks) return navigator.locks.request(GUEST_KEY, start)
    throw new Error('This browser cannot safely create a shared guest save. Sign in to start.')
  }
  const identity = historicalIdentity()
  if (!identity) return startAsNewGuest()
  const credential = guestCredential()
  try {
    return await start()
  } catch (error) {
    if (identity !== 'guest' || !isUnknownGuest(error)) throw error
    forgetGuest(credential)
    return startAsNewGuest()
  }
}

export async function listHistoricalGames({ signal } = {}) {
  const guest = historicalIdentity() === 'guest' ? guestCredential() : null
  try {
    return await historicalRequest(historicalPath, { signal, scope: 'private' })
  } catch (error) {
    if (!guest || !isUnknownGuest(error)) throw error
    forgetGuest(guest)
    return { games: [], records: { scored_games: 0, stars: 0 } }
  }
}

export async function transferHistoricalGames() {
  const credential = guestCredential()
  try {
    await historicalRequest(`${historicalPath}/claim`, { method: 'POST', scope: 'claim' })
  } catch (error) {
    if (!isUnknownGuest(error)) throw error
  }
  forgetGuest(credential)
}
