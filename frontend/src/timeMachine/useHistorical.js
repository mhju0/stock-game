import { useContext, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { UserContext } from '../context/userContext'
import { historicalIdentity, historicalPath, historicalRequest, listHistoricalGames } from './api'

function useIdentityKey() {
  const { currentUserId } = useContext(UserContext)
  const identity = historicalIdentity()
  return identity === 'account' ? `account:${currentUserId}` : identity
}

export function useWindowList() {
  return useQuery({
    queryKey: ['time-machine', 'windows'],
    queryFn: ({ signal }) => historicalRequest(`${historicalPath}/windows`, { signal }),
  })
}

export function useHistoricalRead(path) {
  const identity = useIdentityKey()
  return useQuery({
    queryKey: ['time-machine', identity, path],
    queryFn: ({ signal }) => (path === historicalPath
      ? listHistoricalGames({ signal })
      : historicalRequest(path, { signal, scope: 'private' })),
    enabled: Boolean(identity && path),
    retry: false,
  })
}

export function useHistoricalCommand(game, onSuccess) {
  const queryClient = useQueryClient()
  const last = useRef(null)
  return useMutation({
    mutationFn: async (command) => {
      const body = { ...command, version: game.version }
      const fingerprint = JSON.stringify(body)
      if (last.current?.fingerprint !== fingerprint) {
        last.current = { fingerprint, key: crypto.randomUUID() }
      }
      const result = await historicalRequest(`${historicalPath}/${game.id}/commands`, {
        body, scope: 'private', key: last.current.key,
      })
      last.current = null
      return result
    },
    onSuccess: (result) => {
      onSuccess?.(result)
      return queryClient.invalidateQueries({ queryKey: ['time-machine'] })
    },
  })
}
