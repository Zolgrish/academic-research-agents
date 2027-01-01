import type { Paper, Progress, Run } from './run'

/** Positions along the route (t) and across it (a). The tall map is the wide one turned by 90 degrees. */
const WIDE = { find: 70, parse: 300, analyze: 530, fork: 590, join: 640, write: 760, critique: 930, end: 1130, middle: 110, gap: 50 }
const TALL = { find: 24, parse: 94, analyze: 164, fork: 184, join: 224, write: 262, critique: 352, end: 432, middle: 54, gap: 32 }

const END_LABEL = { not_approved: 'Not approved', revision_failed: 'Not approved', unverified: 'Not verified' } as const

const shortTitle = (title: string) => {
  const name = title.split(':')[0]!.trim()
  return name.length > 22 ? `${name.slice(0, 21).trimEnd()}…` : name
}

/** The same story in words, for screen readers. */
function Transcript({ run }: { run: Run }) {
  const words = (paper: Paper) => {
    if (paper.parse === 'failed') return 'could not be read'
    if (paper.analyze === 'failed') return 'could not be analyzed'
    if (paper.analyze === 'done') return 'analyzed'
    if (paper.analyze === 'active') return 'being analyzed'
    if (paper.parse === 'done') return 'read'
    return paper.parse === 'active' ? 'being read' : 'found'
  }
  return (
    <ul className="sr-only">
      {run.papers.map((p) => <li key={p.arxiv_id}>{p.number && `Source ${p.number}, `}{p.title}: {words(p)}</li>)}
      {run.sentBack.map((score, i) => <li key={i}>The critic sent the review back{score != null && `, ${score}/10`}</li>)}
    </ul>
  )
}

export function RouteMap({ run }: { run: Run }) {
  return (
    <>
      <Transcript run={run} />
      {/* Narrower than 1040px the labels of the wide map would shrink below 12px */}
      <Track run={run} className="hidden min-[1040px]:block" />
      <div className="mt-4 flex gap-5 min-[1040px]:hidden">
        <Track run={run} tall className="w-[270px] shrink-0" />
      </div>
      <ul className="mt-3 grid gap-1.5 min-[1040px]:hidden" aria-hidden>
        {run.papers.map((p) => (
          <li key={p.arxiv_id} className="flex gap-2.5 leading-snug">
            <span className={`bullet line-${p.color}`}>{p.number}</span>
            <span>{p.title}{dropped(p) && <b className="block font-semibold">{dropped(p)}</b>}</span>
          </li>
        ))}
      </ul>
    </>
  )
}

const dropped = (p: Paper) => (p.parse === 'failed' ? 'Could not read' : p.analyze === 'failed' ? 'Could not analyze' : null)

function Track({ run, tall = false, className }: { run: Run; tall?: boolean; className: string }) {
  const at = tall ? TALL : WIDE
  const xy = (t: number, a: number) => (tall ? `${a} ${t}` : `${t} ${a}`)
  const point = (t: number, a: number) => (tall ? { cx: a, cy: t } : { cx: t, cy: a })

  const { step, outcome, papers, sentBack } = run
  const searching = papers.length === 0
  const wrote = run.draft !== null
  const checked = wrote && (step === 'critique' || sentBack.length > 0 || run.critique !== null || run.lastStep === 'critique')
  const judged = outcome !== null && outcome !== 'failed' && outcome !== 'stopped' && outcome !== 'interrupted'
  const write: Progress = step === 'synthesize' || step === 'revise' ? 'active' : wrote ? 'done' : run.lastStep === 'synthesize' && outcome === 'failed' ? 'failed' : 'waiting'
  const critique: Progress = step === 'critique' ? 'active' : checked ? 'done' : 'waiting'
  const lanes = papers.map((p, i) => ({ paper: p, a: at.middle + (i - (papers.length - 1) / 2) * at.gap, join: at.middle + (i - (papers.length - 1) / 2) * 9 }))

  const label = (t: number, text: string, strong = true) => tall
    ? <text x={at.middle + at.gap + 42} y={t + 5} className={strong ? '' : 'quiet'}>{text}</text>
    : <text x={t} y={t < at.fork ? 24 : 72} textAnchor="middle" className={strong ? '' : 'quiet'}>{text}</text>

  return (
    <svg viewBox={tall ? '0 0 270 456' : '54 0 1116 222'} className={`track ${className}`} aria-hidden>
      {/* The route ahead */}
      <g className="ahead">
        <path d={`M${xy(at.write, at.middle)}L${xy(at.end, at.middle)}`} className="line-trunk" />
        {searching && <path d={`M${xy(at.find, at.middle)}L${xy(at.write, at.middle)}`} className="line-trunk" />}
        {lanes.map(({ paper, a, join }) => dropped(paper) === null && (
          <path key={paper.arxiv_id} className={`line-${paper.color}`}
            d={`M${xy(at.find, a)}L${xy(at.fork, a)}L${xy(at.join, join)}L${xy(at.write, join)}`} />
        ))}
      </g>

      {/* The route travelled. Each piece draws itself when it is reached. */}
      {lanes.map(({ paper, a, join }) => (
        <g key={paper.arxiv_id} className={`line-${paper.color}`}>
          <Piece on={paper.parse === 'done' || paper.parse === 'failed'} d={`M${xy(at.find, a)}L${xy(paper.parse === 'failed' ? at.parse - 14 : at.parse, a)}`} />
          <Piece on={paper.analyze === 'done' || paper.analyze === 'failed'} d={`M${xy(at.parse, a)}L${xy(paper.analyze === 'failed' ? at.analyze - 14 : at.analyze, a)}`} />
          <Piece on={paper.number !== null} d={`M${xy(at.analyze, a)}L${xy(at.fork, a)}L${xy(at.join, join)}L${xy(at.write, join)}`} />
          {dropped(paper) && <Buffer t={(paper.parse === 'failed' ? at.parse : at.analyze) - 14} a={a} xy={xy} />}
        </g>
      ))}
      <g className="line-trunk">
        <Piece on={checked} d={`M${xy(at.write, at.middle)}L${xy(at.critique, at.middle)}`} />
        <Piece on={judged} d={`M${xy(at.critique, at.middle)}L${xy(at.end, at.middle)}`} />
      </g>
      {sentBack.slice(0, 2).map((score, i) => {
        const depth = tall ? 38 + i * 16 : 56 + i * 32
        const spread = (tall ? 5 : 8) * (i ? 1 : -1)
        const [from, to, far] = [at.critique + spread, at.write - spread, at.middle + depth]
        return (
          <g key={i}>
            <path className="return" d={`M${xy(from, at.middle)}L${xy(from, far - 12)}Q${xy(from, far)} ${xy(from - 12, far)}L${xy(to + 12, far)}Q${xy(to, far)} ${xy(to, far - 12)}L${xy(to, at.middle)}`} />
            {!tall && <text x={(from + to) / 2} y={far - 7} textAnchor="middle" className="quiet">Sent back{score != null && `, ${score}/10`}</text>}
          </g>
        )
      })}
      {tall && sentBack.length > 0 && label((at.write + at.critique) / 2, `Sent back: ${sentBack.map((s) => (s == null ? '?' : `${s}/10`)).join(', ')}`, false)}

      {searching && <Station {...point(at.find, at.middle)} state={step === 'search' ? 'active' : outcome === 'failed' ? 'failed' : 'waiting'} />}
      {lanes.map(({ paper, a }) => (
        <g key={paper.arxiv_id}>
          <circle {...point(at.find, a)} r={tall ? 10 : 12} className={`start line-${paper.color}`} />
          {paper.number && <text {...center(point(at.find, a))} className="number">{paper.number}</text>}
          {paper.parse !== 'failed' && <Station {...point(at.parse, a)} state={paper.parse} />}
          {paper.parse !== 'failed' && paper.analyze !== 'failed' && <Station {...point(at.analyze, a)} state={paper.analyze} />}
          {!tall && <text x={at.find + 20} y={a - 11} className="quiet">{shortTitle(paper.title)}{paper.year && `, ${paper.year}`}</text>}
          {!tall && dropped(paper) && <text x={(paper.parse === 'failed' ? at.parse : at.analyze) + 2} y={a + 5}>{dropped(paper)}</text>}
        </g>
      ))}
      <Station {...point(at.write, at.middle)} state={write} wide={tall ? 'x' : 'y'} />
      <Station {...point(at.critique, at.middle)} state={critique} wide={tall ? 'x' : 'y'} />
      <circle {...point(at.end, at.middle)} r={tall ? 12 : 15} className={outcome === 'approved' ? 'station approved' : judged ? 'station done' : 'station waiting'} />

      {label(at.find, 'Find')}
      {label(at.parse, 'Read', !searching)}
      {label(at.analyze, 'Analyze', !searching)}
      {label(at.write, 'Write', write !== 'waiting')}
      {label(at.critique, 'Critique', critique !== 'waiting')}
      {label(at.end, (outcome && END_LABEL[outcome as keyof typeof END_LABEL]) ?? 'Approved', judged)}
    </svg>
  )
}

const center = ({ cx, cy }: { cx: number; cy: number }) => ({ x: cx, y: cy + 5, textAnchor: 'middle' as const })

const Piece = ({ on, d }: { on: boolean; d: string }) => <path d={d} pathLength={1} className={`piece ${on ? 'on' : ''}`} />

/** The bar at the end of a line that goes no further. */
const Buffer = ({ t, a, xy }: { t: number; a: number; xy: (t: number, a: number) => string }) => <path d={`M${xy(t, a - 11)}L${xy(t, a + 11)}`} className="buffer" />

function Station({ cx, cy, state, wide }: { cx: number; cy: number; state: Progress; wide?: 'x' | 'y' }) {
  const [w, h] = [wide === 'x' ? 22 : 13, wide === 'y' ? 22 : 13].map((half) => (wide ? half : 9)) as [number, number]
  const box = (grow: number) => ({ x: cx - w - grow, y: cy - h - grow, width: 2 * (w + grow), height: 2 * (h + grow), rx: Math.min(w, h) + grow })
  return (
    <g className={`station ${state}`}>
      {state === 'active' && <rect {...box(5)} className="pulse" />}
      <rect {...box(0)} />
      {state === 'failed' && <path d={`M${cx - 5} ${cy - 5}l10 10m0-10l-10 10`} />}
    </g>
  )
}
