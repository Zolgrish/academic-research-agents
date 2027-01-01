import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError, listRuns, startRun, type RunSummary } from '../api'
import type { Outcome } from '../run'

const EXAMPLES = ['Retrieval-augmented generation', 'Knowledge distillation for object detection', 'Protein structure prediction']

const RESULT: Record<Outcome, string> = {
  approved: 'Approved', not_approved: 'Not approved', unverified: 'Not verified', revision_failed: 'Revision failed',
  failed: 'Failed', stopped: 'Stopped', interrupted: 'Interrupted',
}

const OFFLINE = 'The server does not answer. Start it with "python -m src.api.main", then reload this page.'

export function Home() {
  const navigate = useNavigate()
  const [topic, setTopic] = useState('')
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  useEffect(() => {
    document.title = 'Academic Research Agents'
    listRuns().then(setRuns, () => setProblem(OFFLINE))
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    setStarting(true)
    setProblem(null)
    try {
      navigate(`/runs/${(await startRun(topic)).id}`)
    } catch (error) {
      setStarting(false)
      if (!(error instanceof ApiError)) return setProblem(OFFLINE)
      const busy = error.status === 409
      setProblem(busy ? 'Another run is still going. Only one fits on the GPU, so wait for it or stop it first.' : 'The run could not be started. Check the terminal window of the server.')
      if (busy) listRuns().then(setRuns, () => {})
    }
  }

  return (
    <main>
      <div className="bg-ground">
        <form onSubmit={submit} className="page py-12 min-[900px]:py-16">
          <h1 className="text-[2rem] leading-tight font-extrabold tracking-tight text-balance min-[900px]:text-[2.5rem]"><label htmlFor="topic">Which topic should the agents review?</label></h1>
          <p className="mt-2 max-w-[62ch] text-quiet">They find up to three papers on arXiv, read them and write a cited review. A critic checks every claim before it is approved. This usually takes 5 to 7 minutes.</p>
          <div className="mt-6 flex max-w-[46rem] flex-col gap-3 min-[600px]:flex-row">
            <input id="topic" value={topic} onChange={(e) => setTopic(e.target.value)} required maxLength={300} pattern=".*\S.*" autoComplete="off" aria-describedby={problem ? 'problem' : undefined}
              className="h-13 min-w-0 shrink-0 rounded-lg min-[600px]:flex-1 min-[600px]:shrink border-2 border-ink bg-white px-4 text-lg" />
            <button className="button h-13 px-7 text-lg" disabled={starting}>{starting ? 'Starting…' : 'Start'}</button>
          </div>
          <p id="problem" role="alert" className="mt-3 max-w-[62ch] font-semibold empty:hidden">{problem}</p>
          <p className="mt-4 flex flex-wrap items-baseline gap-x-5 gap-y-1">
            <span className="text-quiet">Try</span>
            {EXAMPLES.map((example) => <button key={example} type="button" className="link py-1 text-left" onClick={() => { setTopic(example); document.getElementById('topic')!.focus() }}>{example}</button>)}
          </p>
        </form>
      </div>
      {runs && <section className="page py-10" aria-labelledby="past">
        <h2 id="past" className="text-2xl font-extrabold">Runs</h2>
        {runs.length ? <Board runs={runs} /> : <p className="mt-2 text-quiet">No runs yet. The first one will be kept here.</p>}
      </section>}
    </main>
  )
}

/** Past runs as a departures board. */
function Board({ runs }: { runs: RunSummary[] }) {
  const date = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
  return (
    <ul className="board mt-4">
      {runs.map((run) => (
        <li key={run.id}>
          <Link to={`/runs/${run.id}`}>
            <span className="tabular-nums text-board-quiet">{date.format(new Date(run.at))}</span>
            <span className="font-semibold wrap-anywhere">{run.topic}</span>
            <span className="tabular-nums min-[700px]:text-right">{run.outcome ? RESULT[run.outcome] : 'Running now'}{run.score != null && run.outcome !== 'unverified' && ` ${run.score}/10`}</span>
          </Link>
        </li>
      ))}
    </ul>
  )
}
