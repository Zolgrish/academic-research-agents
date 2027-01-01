import type { RunEvent } from './run'

const LENGTH = 30_000
const SHORTEST = 900 // the critic decides in a second or two, which in proportion would only be a flash

/** What a recorded run shows after `elapsed` ms of playback: how many events, and the time on its own clock. */
export function playback(events: RunEvent[], elapsed: number): { count: number; now: number; ended: boolean } {
  const times = events.map((event) => Date.parse(event.at))
  const total = times.at(-1)! - times[0]!
  let start = 0
  for (let i = 1; i < times.length; i++) {
    const gap = times[i]! - times[i - 1]!
    const shown = gap < 100 ? 0 : Math.max(SHORTEST, (gap / total) * LENGTH)
    if (elapsed < start + shown) return { count: i, now: times[i - 1]! + (gap * (elapsed - start)) / shown, ended: false }
    start += shown
  }
  return { count: times.length, now: times.at(-1) ?? 0, ended: times.length > 0 }
}
