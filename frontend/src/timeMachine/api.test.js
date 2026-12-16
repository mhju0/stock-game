import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { historicalRequest, listHistoricalGames, startHistoricalGame, transferHistoricalGames } from './api'

const GUEST_KEY = 'stockGameHistoricalGuest'
const TOKEN_KEY = 'stockGameToken'

function jwt(claims) {
  const part = (value) => btoa(JSON.stringify(value)).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '')
  return `${part({ alg: 'HS256', typ: 'JWT' })}.${part(claims)}.signature`
}

const accountToken = () => jwt({ sub: '7', username: 'player', exp: Math.floor(Date.now() / 1000) + 3600 })

function respond(status, body = {}) {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    status,
    ok: status >= 200 && status < 300,
    json: vi.fn().mockResolvedValue(body),
  }))
}

describe('historical requests after the server rejects the account token', () => {
  let store

  beforeEach(() => {
    store = {}
    vi.stubGlobal('localStorage', {
      getItem: (key) => store[key] ?? null,
      setItem: (key, value) => { store[key] = value },
      removeItem: (key) => { delete store[key] },
    })
    vi.stubGlobal('window', { location: { href: '/time-machine' } })
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('drops the token and returns to sign-in', async () => {
    store[TOKEN_KEY] = accountToken()
    respond(401, { detail: 'Could not validate credentials' })

    await expect(historicalRequest('/historical-games', { scope: 'private' })).rejects.toMatchObject({ status: 401 })

    expect(fetch.mock.calls[0][1].headers.Authorization).toMatch(/^Bearer /)
    expect(store[TOKEN_KEY]).toBeUndefined()
    expect(window.location.href).toBe('/login')
  })

  it('keeps a token another tab replaced while the request was in flight', async () => {
    store[TOKEN_KEY] = accountToken()
    let finish
    vi.stubGlobal('fetch', vi.fn(() => new Promise((resolve) => { finish = resolve })))
    const request = historicalRequest('/historical-games', { scope: 'private' })
    const replacement = jwt({ sub: '8', username: 'other', exp: Math.floor(Date.now() / 1000) + 3600 })
    store[TOKEN_KEY] = replacement
    finish({ status: 401, ok: false, json: vi.fn().mockResolvedValue({}) })

    await expect(request).rejects.toMatchObject({ status: 401 })
    expect(store[TOKEN_KEY]).toBe(replacement)
    expect(window.location.href).toBe('/time-machine')
  })

  it('leaves the account alone when a guest credential was rejected', async () => {
    store[GUEST_KEY] = 'g'.repeat(40)
    respond(401, { detail: 'Guest saves were transferred' })

    await expect(historicalRequest('/historical-games', { scope: 'private' })).rejects.toMatchObject({
      status: 401, message: 'Guest saves were transferred',
    })
    expect(store[GUEST_KEY]).toBe('g'.repeat(40))
    expect(window.location.href).toBe('/time-machine')
  })

  it('leaves the account alone when a claim sent both credentials', async () => {
    store[TOKEN_KEY] = accountToken()
    store[GUEST_KEY] = 'g'.repeat(40)
    respond(401, { detail: 'Guest saves were transferred' })

    await expect(historicalRequest('/historical-games/claim', { method: 'POST', scope: 'claim' })).rejects.toMatchObject({ status: 401 })
    expect(store[TOKEN_KEY]).toBeDefined()
    expect(window.location.href).toBe('/time-machine')
  })

  it('does not treat other failures or public requests as a sign-out', async () => {
    store[TOKEN_KEY] = accountToken()
    respond(409, { detail: 'Insufficient cash' })
    await expect(historicalRequest('/historical-games/1/commands', { body: {}, scope: 'private' })).rejects.toMatchObject({ status: 409 })
    respond(401)
    await expect(historicalRequest('/historical-games/windows')).rejects.toMatchObject({ status: 401 })

    expect(store[TOKEN_KEY]).toBeDefined()
    expect(window.location.href).toBe('/time-machine')
  })
})

describe('a guest the server no longer knows', () => {
  const OLD = 'o'.repeat(40)
  const NEW = 'n'.repeat(40)
  const unknown = { status: 401, body: { detail: 'Invalid guest credential' } }
  let store

  function answer(...replies) {
    vi.stubGlobal('fetch', vi.fn(async () => {
      const { status, body = {} } = replies.shift()
      return { status, ok: status < 300, json: async () => body }
    }))
  }

  beforeEach(() => {
    store = { [GUEST_KEY]: OLD }
    vi.stubGlobal('localStorage', {
      getItem: (key) => store[key] ?? null,
      setItem: (key, value) => { store[key] = value },
      removeItem: (key) => { delete store[key] },
    })
    vi.stubGlobal('navigator', { locks: { request: (_name, run) => run() } })
  })

  afterEach(() => { vi.unstubAllGlobals() })

  it('gets a new credential and starts the game', async () => {
    answer(unknown, { status: 201, body: { credential: NEW } }, { status: 201, body: { id: 5 } })
    await expect(startHistoricalGame({ window_id: 1 })).resolves.toEqual({ id: 5 })
    expect(store[GUEST_KEY]).toBe(NEW)
    expect(fetch.mock.calls[2][1].headers['X-Historical-Guest']).toBe(NEW)
  })

  it('shows an empty list instead of an error', async () => {
    answer(unknown)
    await expect(listHistoricalGames()).resolves.toEqual({ games: [], records: { scored_games: 0, stars: 0 } })
    expect(store[GUEST_KEY]).toBeUndefined()
  })

  it('has nothing to transfer, so the transfer is done', async () => {
    store[TOKEN_KEY] = accountToken()
    answer(unknown)
    await expect(transferHistoricalGames()).resolves.toBeUndefined()
    expect(store[GUEST_KEY]).toBeUndefined()
  })

  it.each([
    [401, 'Guest saves were transferred'], [409, 'Delete an existing game before starting another'], [503, 'Unavailable'],
  ])('keeps the credential on %s %s', async (status, detail) => {
    for (const request of [() => startHistoricalGame({}), listHistoricalGames, transferHistoricalGames]) {
      answer({ status, body: { detail } })
      await expect(request()).rejects.toMatchObject({ status })
      expect(store[GUEST_KEY]).toBe(OLD)
    }
  })
})
