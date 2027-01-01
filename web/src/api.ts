import { useEffect, useState } from 'react'
import { takeEvents, type Answer, type StoredPaper } from './library'
import type { Outcome, RunEvent } from './run'

export type RunSummary = { id: string; topic: string; at: string; outcome: Outcome | null; score: number | null }

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`)
  }
}

export const OFFLINE = 'The server does not answer. Start it with "python -m src.api.main", then reload this page.'

async function send(method: string, path: string, body?: object): Promise<Response> {
  const response = await fetch(`./api${path}`, {
    method,
    // The server refuses anything but JSON, so that other sites cannot post to it
    headers: method === 'GET' ? {} : { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  })
  if (!response.ok) throw new ApiError(response.status)
  return response
}

async function request<T>(method: string, path: string, body?: object): Promise<T> {
  return (await send(method, path, body)).json()
}

export const listRuns = () => request<RunSummary[]>('GET', '/runs')
export const startRun = (topic: string) => request<{ id: string }>('POST', '/runs', { topic })
export const stopRun = (id: string) => request<null>('POST', `/runs/${id}/stop`, {})

export const getActiveRun = () => request<{ active_run: string | null }>('GET', '/status').then((status) => status.active_run)
export const listPapers = () => request<StoredPaper[]>('GET', '/papers')
export const deletePapers = () => send('DELETE', '/papers')

/** Streams the answer. onText gets everything written so far. EventSource cannot send a question, so this reads the stream itself. */
export async function ask(question: string, top_k: number, onText: (text: string) => void): Promise<Answer> {
  const reader = (await send('POST', '/ask', { question, top_k })).body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) throw new Error('The stream ended before the answer was finished.')
    const { events, rest } = takeEvents(buffer + value)
    buffer = rest
    for (const { event, data } of events) {
      if (event === 'result') return data as Answer
      if (event === 'text') onText(data as string)
    }
  }
}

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
