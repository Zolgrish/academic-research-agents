import { useEffect, useMemo, useState } from 'react'
import { takeEvents, type Answer, type AnswerSource, type StoredPaper } from './library'
import { playback } from './playback'
import type { Outcome, RunEvent } from './run'

/** The demo has no server. It reads recordings of real runs, see src/api/export.py. */
export const DEMO = import.meta.env.MODE === 'demo'

export type RunSummary = { id: string; topic: string; at: string; outcome: Outcome | null; score: number | null }

export class ApiError extends Error {
  constructor(readonly status: number) {
    super(`HTTP ${status}`)
  }
}

export const OFFLINE = DEMO ? 'The recordings could not be loaded. Reload this page.' : 'The server does not answer. Start it with "python -m src.api.main", then reload this page.'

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

async function recording(name: string): Promise<Response> {
  const response = await fetch(`./${name}`)
  if (!response.ok) throw new ApiError(response.status)
  return response
}
const recorded = async <T>(name: string): Promise<T> => (await recording(name)).json()

export const listRuns = () => (DEMO ? recorded<RunSummary[]>('runs.json') : request<RunSummary[]>('GET', '/runs'))
export const startRun = (topic: string) => request<{ id: string }>('POST', '/runs', { topic })
export const stopRun = (id: string) => request<null>('POST', `/runs/${id}/stop`, {})

export const getActiveRun = () => request<{ active_run: string | null }>('GET', '/status').then((status) => status.active_run)
export const listPapers = () => (DEMO ? recorded<StoredPaper[]>('papers.json') : request<StoredPaper[]>('GET', '/papers'))
export const listAnswers = () => recorded<RecordedAnswer[]>('answers.json')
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

export type RecordedAnswer = { question: string; answer: string; sources: AnswerSource[] }

export type Connection = 'open' | 'lost' | 'failed'
export type Player = { now: number; ended: boolean; skip: () => void; replay: () => void }
export type Followed = { events: RunEvent[]; connection: Connection; player?: Player }

function useLiveRun(id: string): Followed {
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

/** Plays a recorded run from its first event. */
function useRecordedRun(id: string): Followed {
  const [all, setAll] = useState<RunEvent[]>([])
  const [connection, setConnection] = useState<Connection>('open')
  const [elapsed, setElapsed] = useState(0)
  const { count, now, ended } = playback(all, elapsed)
  useEffect(() => {
    recording(`runs/${id}.jsonl`).then((response) => response.text())
      .then((text) => setAll(text.trim().split('\n').map((line) => JSON.parse(line))))
      .catch(() => setConnection('failed'))
  }, [id])
  const playing = all.length > 0 && !ended
  useEffect(() => {
    if (!playing) return
    let last = performance.now()
    const timer = setInterval(() => {
      const step = performance.now() - last
      last += step
      setElapsed((before) => before + step)
    }, 100)
    return () => clearInterval(timer)
  }, [playing])
  const events = useMemo(() => all.slice(0, count), [all, count])
  return { events, connection, player: { now, ended, skip: () => setElapsed(Infinity), replay: () => setElapsed(0) } }
}

/** Every event of a run, and new ones as they happen. Mount with key={id}. */
export const useRun = DEMO ? useRecordedRun : useLiveRun
