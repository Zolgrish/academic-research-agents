import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, startRun, stopRun, useRun, type Player } from '../api'
import { BackIcon, DownloadIcon, WarningIcon } from '../icons'
import { Review } from '../Review'
import { RouteMap } from '../RouteMap'
import { buildRun, summarize, type Outcome, type Run, type Step } from '../run'

/** Every ending that leaves a review the critic did not approve. */
const WARNING: Partial<Record<Outcome, string>> = {
  not_approved: 'The critic did not approve this review. Check the points below before you use it.',
  unverified: 'The critic could not check this review. Nothing in it has been verified.',
  revision_failed: 'The critic found mistakes and the revision failed. This is the version from before the revision.',
  stopped: 'The run was stopped before the critic approved this review.',
  interrupted: 'The server was shut down before the critic approved this review.',
  failed: 'The run failed before the critic approved this review.',
}

const FAILURE: Record<Step, string> = {
  search: 'No paper could be found. Either arXiv has no match, or the language model did not answer. Try broader words, and check that Ollama is running.',
  parse: 'None of the papers could be downloaded and read.',
  analyze: 'None of the papers could be analyzed. Check that Ollama is running.',
  synthesize: 'The papers were analyzed, but the review could not be written.',
  critique: 'The review could not be checked.',
  revise: 'The review could not be revised.',
}

export function RunPage() {
  const { id = '' } = useParams()
  const { events, connection, player } = useRun(id)
  const run = useMemo(() => buildRun(events), [events])

  useEffect(() => {
    document.title = run.topic ? `${run.topic}, Academic Research Agents` : 'Academic Research Agents'
  }, [run.topic])

  if (connection === 'failed' && events.length === 0) {
    return (
      <main className="page py-16">
        <h1 className="text-3xl font-extrabold">This run could not be opened</h1>
        <p className="mt-2 text-quiet">{player ? 'It is not part of this demo, or it could not be loaded.' : 'It does not exist, or the server is not running.'}</p>
        <Link to="/" className="link mt-4 inline-block">Back to all runs</Link>
      </main>
    )
  }
  if (!run.topic) return <main className="page py-16 text-quiet" role="status">Opening the run…</main>
  return (
    <main>
      <div className="bg-ground">
        <div className="page pt-5 pb-5">
          <Link to="/" className="link inline-flex items-center gap-1.5 py-1"><BackIcon />All runs</Link>
          <div className="mt-2 flex flex-col items-start justify-between gap-x-8 gap-y-3 min-[700px]:flex-row">
            <div className="min-w-0">
              <h1 className="text-[1.875rem] leading-tight font-extrabold tracking-tight text-balance wrap-anywhere">{run.topic}</h1>
              <p className="mt-1 text-quiet"><span role="status">{summarize(run)}</span><Clock run={run} now={player?.now} /></p>
            </div>
            {player ? (
              <div className="flex flex-wrap gap-3">
                <button type="button" className="button-quiet" onClick={player.ended ? player.replay : player.skip}>{player.ended ? 'Play again' : 'Skip to result'}</button>
                {run.outcome && run.draft && <Download run={run} />}
              </div>
            ) : run.outcome ? run.draft && <Download run={run} /> : <Stop id={id} run={run} />}
          </div>
          {connection !== 'open' && !run.outcome && <p role="alert" className="mt-2 font-semibold">Connection lost. Trying again…</p>}
          <RouteMap run={run} />
        </div>
      </div>
      <div className="page py-8">
        <Notice run={run} player={player} />
        {run.draft !== null && <Review run={run} />}
      </div>
    </main>
  )
}

/** Says, above the review, how far it can be trusted. */
function Notice({ run, player }: { run: Run; player?: Player }) {
  const { outcome, critique, lastStep } = run
  if (outcome && run.draft === null) {
    return (
      <div className="max-w-[62ch]">
        <p className="text-lg">
          {outcome === 'failed' && lastStep ? FAILURE[lastStep] : outcome === 'interrupted' ? 'The server was shut down during this run, before a review was written.' : outcome === 'stopped' ? 'This run was stopped before a review was written.' : 'This run ended without a review.'}
          {outcome === 'failed' && ' The terminal window of the server has the details.'}
        </p>
        {!player && <Again topic={run.topic} />}
      </div>
    )
  }
  if (run.draft === null) return <p className="text-quiet">The review appears here as soon as the first draft is written.{!player && ' You can close this page, the run goes on.'}</p>
  const text = outcome ? WARNING[outcome] : run.step === 'revise' ? 'The critic found mistakes in this draft. It is being corrected.' : 'This is a draft. The critic has not approved it yet.'
  if (!text) return null
  return (
    <div className="mb-8 flex max-w-[68ch] gap-3 rounded-lg border border-caution-rule bg-caution p-4">
      <WarningIcon />
      <div className="min-w-0">
        <p className="font-extrabold">{text}</p>
        {run.fallback && <p className="mt-1">No language model could write the review, so this only lists what was found in each paper.</p>}
        {critique?.feedback && <p className="mt-1 whitespace-pre-line wrap-anywhere">{critique.feedback}</p>}
      </div>
    </div>
  )
}

/** now is given when the run is played back. */
function Clock({ run, now: playedTo }: { run: Run; now?: number }) {
  const [clock, setNow] = useState(Date.now)
  const now = playedTo ?? clock
  const ticking = !run.outcome && playedTo === undefined
  useEffect(() => {
    if (!ticking) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [ticking])
  if (run.outcome === 'interrupted') return null // the log ends when the server was started again
  const seconds = Math.max(0, Math.round(((run.outcome ? Date.parse(run.lastAt) : now) - Date.parse(run.startedAt)) / 1000))
  return <span className="tabular-nums">{`, ${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`}</span>
}

function Stop({ id, run }: { id: string; run: Run }) {
  const [state, setState] = useState<'ready' | 'asked' | 'failed'>('ready')
  const unit = run.step === 'parse' || run.step === 'analyze' ? 'paper' : 'step'
  return (
    <div>
      <button type="button" className="button-quiet" disabled={state === 'asked'} onClick={() => { setState('asked'); stopRun(id).catch(() => setState('failed')) }}>
        {state === 'asked' ? `Stopping after this ${unit}…` : `Stop after this ${unit}`}
      </button>
      {state === 'failed' && <p role="alert" className="mt-1">It could not be stopped. Try again.</p>}
    </div>
  )
}

function Again({ topic }: { topic: string }) {
  const navigate = useNavigate()
  const [problem, setProblem] = useState('')
  const start = () => startRun(topic).then(
    ({ id }) => navigate(`/runs/${id}`),
    (error) => setProblem(error instanceof ApiError && error.status === 409 ? 'Another run is still going.' : 'The run could not be started.'),
  )
  return (
    <>
      <button type="button" className="button mt-5 h-11 px-5" onClick={start}>Run this topic again</button>
      <p role="alert" className="mt-2 font-semibold empty:hidden">{problem}</p>
    </>
  )
}

function Download({ run }: { run: Run }) {
  const save = () => {
    const url = URL.createObjectURL(new Blob([run.draft!], { type: 'text/markdown' }))
    const name = run.topic.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '-').replace(/^-|-$/g, '').slice(0, 60)
    Object.assign(document.createElement('a'), { href: url, download: `${name || 'review'}.md` }).click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  return <button type="button" className="button-quiet" onClick={save}><DownloadIcon />Download .md</button>
}
