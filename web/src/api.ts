import { useEffect, useState } from 'react'
import type { Outcome, RunEvent } from './run'

export type RunSummary = { id: string; topic: string; at: string; outcome: Outcome | null; score: number | null }

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`)
  }
}

async function request<T>(method: string, path: string, body?: object): Promise<T> {
  const response = await fetch(`./api${path}`, {
    method,
    // The server refuses anything but JSON, so that other sites cannot post to it
    headers: method === 'GET' ? {} : { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  })
  if (!response.ok) throw new ApiError(response.status)
  return response.json()
}

export const listRuns = () => request<RunSummary[]>('GET', '/runs')
export const startRun = (topic: string) => request<{ id: string }>('POST', '/runs', { topic })
export const stopRun = (id: string) => request<null>('POST', `/runs/${id}/stop`, {})

export type Connection = 'open' | 'lost' | 'failed'

/** Every event of a run, and new ones as they happen. Mount with key={id}. */
export function useRun(id: string): { events: RunEvent[]; connection: Connection } {
  const [events, setEvents] = useState<RunEvent[]>([])
  const [connection, setConnection] = useState<Connection>('open')
  useEffect(() => {
    const source = new EventSource(`./api/runs/${id}/events`)
    source.onopen = () => setConnection('open')
    source.onmessage = (message) => {
      const event: RunEvent = JSON.parse(message.data)
      setEvents((seen) => [...seen, event])
      if (event.type === 'run_finished') source.close()
    }
    // The browser reconnects by itself after a network error, but not after an error page
    source.onerror = () => setConnection(source.readyState === EventSource.CLOSED ? 'failed' : 'lost')
    return () => source.close()
  }, [id])
  return { events, connection }
}
