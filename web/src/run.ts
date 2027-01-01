/** One run is a list of events. This file turns that list into what the page shows. */

export type Step = 'search' | 'parse' | 'analyze' | 'synthesize' | 'critique' | 'revise'
export type Outcome = 'approved' | 'not_approved' | 'unverified' | 'revision_failed' | 'failed' | 'stopped' | 'interrupted'

export type Critique = { is_valid: boolean | null; score: number | null; feedback: string }

/** Written by a language model, so any field can be missing. */
export type Analysis = {
  arxiv_id: string
  metadata: { title: string; authors?: string[]; year?: number }
  one_sentence_summary?: string
  methodology?: { core_method?: string }
  key_findings?: { main_results?: string }
  critical_analysis?: { limitations?: string[] }
  relevance_score?: number | null
  novelty_score?: number | null
}

type FoundPaper = { arxiv_id: string; title: string; authors: string[] | null; year: number | null }

export type RunEvent = { id: number; at: string } & (
  | { type: 'run_started'; data: { topic: string } }
  | { type: 'step_started'; data: { step: Step } }
  | { type: 'papers_found'; data: { papers: FoundPaper[] } }
  | { type: 'paper_done'; data: { step: 'parse' | 'analyze'; arxiv_id: string; ok: boolean } }
  | { type: 'analyses'; data: { analyses: Analysis[] } }
  | { type: 'draft'; data: { markdown: string; fallback: boolean } }
  | { type: 'critique'; data: Critique }
  | { type: 'run_finished'; data: { outcome: Outcome; step: Step | null } }
)

export type Progress = 'waiting' | 'active' | 'done' | 'failed'

export type Paper = FoundPaper & {
  color: number // place in the search results, never changes
  number: number | null // citation number, known once the papers are analyzed
  parse: Progress
  analyze: Progress
}

export type Run = {
  topic: string
  startedAt: string
  lastAt: string
  step: Step | null // null before the first step and after the end
  papers: Paper[]
  analyses: Analysis[]
  draft: string | null
  fallback: boolean
  critique: Critique | null
  sentBack: (number | null)[] // the score each time the critic asked for a revision
  outcome: Outcome | null
  lastStep: Step | null
}

export function buildRun(events: RunEvent[]): Run {
  const run: Run = {
    topic: '', startedAt: '', lastAt: '', step: null, papers: [], analyses: [], draft: null, fallback: false,
    critique: null, sentBack: [], outcome: null, lastStep: null,
  }
  let lastId = 0
  for (const event of events) {
    if (event.id <= lastId) continue // sent again after a reconnect
    lastId = event.id
    run.startedAt ||= event.at
    run.lastAt = event.at
    switch (event.type) {
      case 'run_started':
        run.topic = event.data.topic
        break
      case 'step_started':
        run.step = run.lastStep = event.data.step
        if (event.data.step === 'revise') run.sentBack.push(run.critique?.score ?? null)
        break
      case 'papers_found':
        run.papers = event.data.papers.map((p, color) => ({ ...p, color, number: null, parse: 'waiting', analyze: 'waiting' }))
        break
      case 'paper_done': {
        const { step, arxiv_id, ok } = event.data
        const paper = run.papers.find((p) => p.arxiv_id === arxiv_id)
        if (paper) paper[step] = ok ? 'done' : 'failed'
        break
      }
      case 'analyses':
        run.analyses = event.data.analyses
        for (const paper of run.papers) {
          const index = run.analyses.findIndex((a) => a.arxiv_id === paper.arxiv_id)
          paper.number = index < 0 ? null : index + 1
        }
        break
      case 'draft':
        run.draft = event.data.markdown
        run.fallback = event.data.fallback
        run.critique = null // it was about the previous draft
        break
      case 'critique':
        run.critique = event.data
        break
      case 'run_finished':
        run.outcome = event.data.outcome
        run.step = null
    }
  }
  const { step } = run
  if (step === 'parse' || step === 'analyze') {
    // The pipeline takes one paper at a time
    const next = run.papers.find((p) => p[step] === 'waiting' && (step === 'parse' || p.parse === 'done'))
    if (next) next[step] = 'active'
  }
  return run
}

const DOING: Record<Step, string> = {
  search: 'searching', parse: 'reading papers', analyze: 'analyzing papers',
  synthesize: 'writing the review', critique: 'checking the review', revise: 'revising the review',
}

/** The state of the run in one line. */
export function summarize(run: Run): string {
  const { outcome, step, critique } = run
  const score = critique?.score == null ? '' : ` ${critique.score}/10`
  if (outcome === 'failed' || outcome === 'stopped' || outcome === 'interrupted') {
    const verb = { failed: 'Failed', stopped: 'Stopped', interrupted: 'Interrupted' }[outcome]
    return run.lastStep ? `${verb} while ${DOING[run.lastStep]}` : verb
  }
  if (outcome) {
    const count = run.analyses.length
    const revised = ['', 'revised once', 'revised twice'][run.sentBack.length] ?? `revised ${run.sentBack.length} times`
    const verdict = {
      approved: `approved${score}`,
      not_approved: `not approved${score && `,${score}`}`,
      unverified: 'not verified',
      revision_failed: 'the revision failed',
    }[outcome]
    return [`${count} ${count === 1 ? 'paper' : 'papers'}`, outcome !== 'revision_failed' && revised, verdict].filter(Boolean).join(', ')
  }
  const position = (key: 'parse' | 'analyze', list: Paper[]) =>
    `${Math.min(list.filter((p) => p[key] === 'done' || p[key] === 'failed').length + 1, list.length)} of ${list.length}`
  switch (step) {
    case 'search': return 'Searching arXiv'
    case 'parse': return `Reading paper ${position('parse', run.papers)}`
    case 'analyze': return `Analyzing paper ${position('analyze', run.papers.filter((p) => p.parse === 'done'))}`
    case 'synthesize': return 'Writing the review'
    case 'critique': return `The critic is checking the ${run.sentBack.length ? 'revision' : 'draft'}`
    case 'revise': return `Revising the review${score && `, the critic gave it${score}`}`
    default: return 'Starting'
  }
}

type Node = { type: string; value?: string; url?: string; children?: Node[] }

/** Markdown plugin: [1] and [1, 2] become links to #source-n, unless a number has no source. */
export function remarkCitations(known: number[]) {
  const visit = (node: Node) => {
    node.children = node.children?.flatMap((child) => {
      if (child.type !== 'text') {
        if (child.type !== 'link') visit(child)
        return [child]
      }
      const parts: Node[] = []
      let rest = 0
      const text = child.value!
      for (const match of text.matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)) {
        const numbers = match[1]!.split(',').map(Number)
        if (numbers.some((n) => !known.includes(n))) continue
        if (match.index > rest) parts.push({ type: 'text', value: text.slice(rest, match.index) })
        for (const n of numbers) parts.push({ type: 'link', url: `#source-${n}`, children: [{ type: 'text', value: String(n) }] })
        rest = match.index + match[0].length
      }
      if (rest < text.length) parts.push({ type: 'text', value: text.slice(rest) })
      return parts
    })
  }
  return (tree: Node) => visit(tree)
}
