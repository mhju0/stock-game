// @vitest-environment node
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import process from 'node:process'
import { describe, expect, it } from 'vitest'

function deployedHeaders() {
  const config = JSON.parse(readFileSync(join(process.cwd(), 'vercel.json'), 'utf8'))
  return config.headers.flatMap((rule) => rule.headers)
}

describe('deployed frontend security headers', () => {
  it('restricts scripts and API connections with a Content Security Policy', () => {
    const policy = deployedHeaders().find(
      (header) => header.key === 'Content-Security-Policy',
    )?.value

    expect(policy).toContain("default-src 'self'")
    expect(policy).toContain("script-src 'self'")
    expect(policy).toContain("connect-src 'self' https://stock-game-6411.onrender.com")
    expect(policy).toContain("object-src 'none'")
    expect(policy).toContain("frame-ancestors 'none'")
  })

  it('denies device and payment features the app never uses', () => {
    const policy = deployedHeaders().find((header) => header.key === 'Permissions-Policy')?.value

    for (const feature of ['camera', 'microphone', 'geolocation', 'payment', 'usb']) {
      expect(policy).toContain(`${feature}=()`)
    }
  })
})

describe('deployed asset caching', () => {
  const config = JSON.parse(readFileSync(join(process.cwd(), 'vercel.json'), 'utf8'))
  const matches = (source, path) => new RegExp(`^${source}$`).test(path)
  const cacheRules = config.headers.filter((rule) => rule.headers.some(({ key }) => key === 'Cache-Control'))

  it('keeps content-hashed files for a year and nothing else', () => {
    expect(cacheRules).toHaveLength(1)
    expect(cacheRules[0].headers[0].value).toBe('public, max-age=31536000, immutable')
    expect(matches(cacheRules[0].source, '/assets/index-abc123.js')).toBe(true)
    for (const path of ['/', '/index.html', '/login', '/theme.js', '/guide.css', '/favicon.svg']) {
      expect(matches(cacheRules[0].source, path)).toBe(false)
    }
  })

  it('never answers a missing asset with the page, which would be cached as that asset', () => {
    const [{ source }] = config.rewrites
    expect(matches(source, '/assets/gone-abc123.js')).toBe(false)
    for (const path of ['/', '/login', '/time-machine/games/5', '/games']) {
      expect(matches(source, path)).toBe(true)
    }
  })

  it('loads the font from the hashed files', () => {
    const css = readFileSync(join(process.cwd(), 'src/stockTheme.css'), 'utf8')
    expect(css).toContain("url('./fonts/PretendardVariable.woff2')")
  })
})
