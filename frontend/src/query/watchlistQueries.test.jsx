import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiFetchOrThrow } from '../api'
import { useWatchlistContainsQuery, useWatchlistToggleMutation } from './queries'

vi.mock('../api', () => ({
  ApiRequestError: class extends Error {},
  apiFetchOrThrow: vi.fn(),
  apiFetch: vi.fn(),
}))

function wrapper({ children }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe('watchlist requests', () => {
  afterEach(() => {
    cleanup()
    vi.clearAllMocks()
  })

  it('encodes the ticker so it cannot add parameters or path segments', async () => {
    apiFetchOrThrow.mockResolvedValue({ contains: false })
    const hostile = 'A&ticker=B/../C'

    renderHook(() => useWatchlistContainsQuery(1, hostile), { wrapper })
    await waitFor(() => expect(apiFetchOrThrow).toHaveBeenCalledWith('/watchlist/contains?ticker=A%26ticker%3DB%2F..%2FC'))

    const { result } = renderHook(() => useWatchlistToggleMutation(1), { wrapper })
    await act(() => result.current.mutateAsync({ ticker: hostile, isInWatchlist: false }))
    await act(() => result.current.mutateAsync({ ticker: hostile, isInWatchlist: true }))
    expect(apiFetchOrThrow).toHaveBeenCalledWith('/watchlist/add?ticker=A%26ticker%3DB%2F..%2FC', { method: 'POST' })
    expect(apiFetchOrThrow).toHaveBeenCalledWith('/watchlist/remove/A%26ticker%3DB%2F..%2FC', { method: 'DELETE' })
  })

  it('leaves ordinary symbols unchanged', async () => {
    apiFetchOrThrow.mockResolvedValue({ contains: true })
    renderHook(() => useWatchlistContainsQuery(1, '005930.KS'), { wrapper })
    renderHook(() => useWatchlistContainsQuery(1, 'BRK-B'), { wrapper })
    await waitFor(() => expect(apiFetchOrThrow).toHaveBeenCalledWith('/watchlist/contains?ticker=BRK-B'))
    expect(apiFetchOrThrow).toHaveBeenCalledWith('/watchlist/contains?ticker=005930.KS')
  })
})
