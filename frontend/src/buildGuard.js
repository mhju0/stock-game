// Checked by vite.config.js before a build. A production deployment must talk
// to an HTTPS API on a real host and must not ship the developer fund tools.

const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '0.0.0.0', '[::1]'])

export function buildProblems(env, { production }) {
  const apiUrl = env.VITE_API_URL?.trim()
  if (!apiUrl) {
    return ['VITE_API_URL is required to build. For local verification use ./scripts/verify.sh.']
  }
  if (!production) return []

  const problems = []
  let url = null
  try {
    url = new URL(apiUrl)
  } catch {
    problems.push('VITE_API_URL must be an absolute URL for a production build.')
  }
  if (url && url.protocol !== 'https:') {
    problems.push('VITE_API_URL must use https for a production build.')
  }
  if (url && (LOOPBACK_HOSTS.has(url.hostname) || url.hostname.endsWith('.localhost'))) {
    problems.push('VITE_API_URL must not point at this machine for a production build.')
  }
  if (env.VITE_ENABLE_DEV_TOOLS === 'true') {
    problems.push('VITE_ENABLE_DEV_TOOLS must not be true for a production build.')
  }
  return problems
}
