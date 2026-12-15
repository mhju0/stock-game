// @vitest-environment node
import { describe, expect, it } from 'vitest'
import { buildProblems } from './buildGuard'

const API = 'https://api.example.com'

describe('build guard', () => {
  it('requires an API URL for every build', () => {
    for (const env of [{}, { VITE_API_URL: '' }, { VITE_API_URL: '   ' }]) {
      expect(buildProblems(env, { production: false })).toHaveLength(1)
      expect(buildProblems(env, { production: true })).toHaveLength(1)
    }
  })

  it('lets local, CI and preview builds use a local API and the developer tools', () => {
    const env = { VITE_API_URL: 'http://127.0.0.1:8000', VITE_ENABLE_DEV_TOOLS: 'true' }
    expect(buildProblems(env, { production: false })).toEqual([])
  })

  it('accepts an HTTPS API on a real host for production', () => {
    expect(buildProblems({ VITE_API_URL: API }, { production: true })).toEqual([])
    expect(buildProblems({ VITE_API_URL: API, VITE_ENABLE_DEV_TOOLS: 'false' }, { production: true })).toEqual([])
  })

  it.each([
    'http://api.example.com',
    'https://localhost:8000',
    'https://127.0.0.1',
    'https://[::1]:8000',
    'https://app.localhost',
    'http://127.0.0.1:8000',
    'api.example.com',
  ])('refuses %s as the production API', (url) => {
    expect(buildProblems({ VITE_API_URL: url }, { production: true })).not.toEqual([])
  })

  it('refuses to ship the developer fund tools to production', () => {
    const problems = buildProblems({ VITE_API_URL: API, VITE_ENABLE_DEV_TOOLS: 'true' }, { production: true })
    expect(problems).toEqual(['VITE_ENABLE_DEV_TOOLS must not be true for a production build.'])
  })
})
