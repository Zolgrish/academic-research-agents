import { expect, test } from 'vitest'
import { playback } from './playback'
import type { RunEvent } from './run'

/** Events at these seconds. */
const log = (...seconds: number[]) => seconds.map((s, i) => ({ id: i + 1, at: new Date(1e12 + s * 1000).toISOString(), type: 'step_started', data: { step: 'search' } }) as RunEvent)
const at = (now: number) => (now - 1e12) / 1000

test('a long run takes about half a minute, in proportion, on the clock of the recording', () => {
  const events = log(0, 100, 300)
  expect(playback(events, 0)).toEqual({ count: 1, now: 1e12, ended: false })
  const early = playback(events, 5_000)
  expect([early.count, at(early.now)]).toEqual([1, 50])
  const late = playback(events, 20_000)
  expect([late.count, at(late.now), late.ended]).toEqual([2, 200, false])
  expect(playback(events, 30_000)).toEqual({ count: 3, now: 1e12 + 300_000, ended: true })
})

test('a step of one second stays visible', () => {
  const events = log(0, 299, 300)
  expect(playback(events, 30_000 * (299 / 300) + 850).count).toBe(2)
  expect(playback(events, 30_000 * (299 / 300) + 950).ended).toBe(true)
})

test('events written together appear together', () => {
  expect(playback(log(0, 100, 100.02, 300), 10_000).count).toBe(3)
})

test('skipping shows everything, and an empty log is not an end', () => {
  expect(playback(log(0, 1, 2), Infinity)).toMatchObject({ count: 3, ended: true })
  expect(playback([], Infinity)).toMatchObject({ count: 0, ended: false })
})
