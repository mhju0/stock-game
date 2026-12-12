import { expect, it } from 'vitest'
import en from './en.json'
import ko from './ko.json'

// Every literal t('section.key') in the app must resolve in both languages, so
// pruning unused copy can never remove a string that is still rendered.
const sources = import.meta.glob(['../**/*.{js,jsx}', '!../**/*.test.{js,jsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
})

function hasKey(resource, key) {
  const parts = key.split('.')
  const leaf = parts.pop()
  const section = parts.reduce((node, part) => node?.[part], resource)
  if (!section || typeof section !== 'object') return false
  return [leaf, `${leaf}_one`, `${leaf}_other`].some((name) => typeof section[name] === 'string')
}

function referencedKeys() {
  const keys = new Set()
  const pattern = /\bt\(\s*['"]([a-zA-Z]\w*(?:\.\w+)+)['"]/g
  for (const source of Object.values(sources)) {
    for (const match of source.matchAll(pattern)) keys.add(match[1])
  }
  return [...keys].sort()
}

it('finds the literal translation keys used by the app', () => {
  expect(referencedKeys().length).toBeGreaterThan(100)
})

it.each([['en', en], ['ko', ko]])('resolves every referenced key in %s', (_lang, resource) => {
  expect(referencedKeys().filter((key) => !hasKey(resource, key))).toEqual([])
})
