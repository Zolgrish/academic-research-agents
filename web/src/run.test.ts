import { describe, expect, test } from 'vitest'
import { buildRun, remarkCitations, summarize, type RunEvent } from './run'

const papers = [1, 2, 3].map((n) => ({ arxiv_id: `p${n}`, title: `Paper ${n}: a subtitle`, authors: ['A'], year: 2024 }))
const analysis = (n: number) => ({ arxiv_id: `p${n}`, metadata: { title: `Paper ${n}`, authors: ['A'], year: 2024 } })
const no = { is_valid: false, score: 6, feedback: 'Wrong number in [1].' }
const yes = { is_valid: true, score: 10, feedback: 'No issues found' }

/** [type, data] pairs, one second apart. */
function log(...items: [string, object?][]): RunEvent[] {
  return items.map(([type, data = {}], i) => ({ id: i + 1, at: new Date(1e12 + i * 1000).toISOString(), type, data }) as RunEvent)
}
const step = (name: string): [string, object] => ['step_started', { step: name }]
const done = (name: string, n: number, ok = true): [string, object] => ['paper_done', { step: name, arxiv_id: `p${n}`, ok }]

const found: [string, object?][] = [['run_started', { topic: 'rag' }], step('search'), ['papers_found', { papers }]]
const read: [string, object?][] = [...found, step('parse'), done('parse', 1), done('parse', 2), done('parse', 3)]
const analyzed: [string, object?][] = [
  ...read, step('analyze'), done('analyze', 1), done('analyze', 2), done('analyze', 3),
  ['analyses', { analyses: [1, 2, 3].map(analysis) }],
]
const drafted: [string, object?][] = [...analyzed, step('synthesize'), ['draft', { markdown: 'Draft [1]', fallback: false }], step('critique')]
const end = (outcome: string, name: string): [string, object] => ['run_finished', { outcome, step: name }]

describe('buildRun', () => {
  test('only the first unfinished paper is active, because papers are processed one by one', () => {
    const run = buildRun(log(...found, step('parse'), done('parse', 1)))
    expect(run.papers.map((p) => p.parse)).toEqual(['done', 'active', 'waiting'])
    expect(run.papers.map((p) => p.analyze)).toEqual(['waiting', 'waiting', 'waiting'])
  })

  test('a dropped paper keeps its colour and the others are renumbered', () => {
    const run = buildRun(log(
      ...found, step('parse'), done('parse', 1, false), done('parse', 2), done('parse', 3),
      step('analyze'), done('analyze', 2), done('analyze', 3), ['analyses', { analyses: [analysis(2), analysis(3)] }],
    ))
    expect(run.papers.map((p) => [p.color, p.parse, p.analyze, p.number])).toEqual([
      [0, 'failed', 'waiting', null], [1, 'done', 'done', 1], [2, 'done', 'done', 2],
    ])
  })

  test('a paper that was not read is never shown as being analyzed', () => {
    const run = buildRun(log(...found, step('parse'), done('parse', 1, false), done('parse', 2), done('parse', 3), step('analyze')))
    expect(run.papers.map((p) => p.analyze)).toEqual(['waiting', 'active', 'waiting'])
  })

  test('nothing is active once the run has ended', () => {
    for (const outcome of ['stopped', 'interrupted']) {
      const run = buildRun(log(...found, step('parse'), done('parse', 1), end(outcome, 'parse')))
      expect(run.papers.map((p) => p.parse)).toEqual(['done', 'waiting', 'waiting'])
      expect(run.step).toBeNull()
    }
  })

  test('the newest draft and every time the critic sent it back are kept', () => {
    const run = buildRun(log(
      ...drafted, ['critique', no], step('revise'), ['draft', { markdown: 'Better [1]', fallback: false }], step('critique'),
      ['critique', yes], end('approved', 'critique'),
    ))
    expect(run.draft).toBe('Better [1]')
    expect(run.sentBack).toEqual([6])
    expect(run.critique).toEqual(yes)
    expect(run.outcome).toBe('approved')
  })

  test('a final rejection is not a loop back to the writer', () => {
    const run = buildRun(log(...drafted, ['critique', no], end('not_approved', 'critique')))
    expect(run.sentBack).toEqual([])
  })

  test('what the critic said about an older draft is dropped with it', () => {
    const events = [...drafted, ['critique', no], step('revise')] as [string, object?][]
    expect(buildRun(log(...events)).critique).toEqual(no)
    const run = buildRun(log(...events, ['draft', { markdown: 'Better', fallback: false }], step('critique'), end('unverified', 'critique')))
    expect(run.critique).toBeNull()
    expect(run.sentBack).toEqual([6])
  })

  test('an event that arrives twice after a reconnect counts once', () => {
    const events = log(...drafted, ['critique', no], step('revise'))
    expect(buildRun([...events, ...events.slice(-2)]).sentBack).toEqual([6])
  })
})

describe('summarize', () => {
  const cases: [string, [string, object?][]][] = [
    ['Starting', [['run_started', { topic: 'rag' }]]],
    ['Searching arXiv', [['run_started', { topic: 'rag' }], step('search')]],
    ['Reading paper 2 of 3', [...found, step('parse'), done('parse', 1)]],
    ['Analyzing paper 1 of 3', [...read, step('analyze')]],
    ['Writing the review', [...analyzed, step('synthesize')]],
    ['The critic is checking the draft', drafted],
    ['Revising the review, the critic gave it 6/10', [...drafted, ['critique', no], step('revise')]],
    ['3 papers, approved 10/10', [...drafted, ['critique', yes], end('approved', 'critique')]],
    ['3 papers, not approved, 6/10', [...drafted, ['critique', no], end('not_approved', 'critique')]],
    // The node crashed, so there is no critique event
    ['3 papers, not verified', [...drafted, end('unverified', 'critique')]],
    ['Stopped while reading papers', [...found, step('parse'), end('stopped', 'parse')]],
    ['Interrupted while searching', [['run_started', { topic: 'rag' }], step('search'), end('interrupted', 'search')]],
    ['Failed while searching', [['run_started', { topic: 'rag' }], step('search'), end('failed', 'search')]],
    ['Interrupted', [['run_started', { topic: 'rag' }], ['run_finished', { outcome: 'interrupted', step: null }]]],
  ]
  test.each(cases)('%s', (text, items) => expect(summarize(buildRun(log(...items)))).toBe(text))

  test('revisions are counted', () => {
    const again: [string, object?][] = [['critique', no], step('revise'), ['draft', { markdown: 'x', fallback: false }], step('critique')]
    expect(summarize(buildRun(log(...drafted, ...again, ['critique', yes], end('approved', 'critique'))))).toBe('3 papers, revised once, approved 10/10')
    expect(summarize(buildRun(log(...drafted, ...again, ...again, ['critique', yes], end('approved', 'critique'))))).toBe('3 papers, revised twice, approved 10/10')
  })

  test('one paper', () => {
    const run = buildRun(log(
      ['run_started', { topic: 'rag' }], step('search'), ['papers_found', { papers: papers.slice(0, 1) }], step('parse'), done('parse', 1),
      step('analyze'), done('analyze', 1), ['analyses', { analyses: [analysis(1)] }], step('synthesize'),
      ['draft', { markdown: 'x', fallback: false }], step('critique'), ['critique', yes], end('approved', 'critique'),
    ))
    expect(summarize(run)).toBe('1 paper, approved 10/10')
  })
})

describe('remarkCitations', () => {
  const links = (value: string, numbers = [1, 2, 3]) => {
    const tree = { type: 'root', children: [{ type: 'paragraph', children: [{ type: 'text', value }] }] }
    remarkCitations(numbers)(tree)
    return tree.children[0]!.children.map((n: any) => (n.type === 'link' ? n.url : n.value))
  }
  test('single, grouped and adjacent citations', () => {
    expect(links('RAG [1] and [2, 3][1].')).toEqual(['RAG ', '#source-1', ' and ', '#source-2', '#source-3', '#source-1', '.'])
  })
  test('a number without a source stays as text', () => {
    expect(links('See [7] and [1, 7] and [0].')).toEqual(['See [7] and [1, 7] and [0].'])
  })
  test('an answer can cite source 3 without having a source 2', () => {
    expect(links('See [3], [2] and [1, 3].', [1, 3])).toEqual(['See ', '#source-3', ', [2] and ', '#source-1', '#source-3', '.'])
  })
  test('text inside a link is left alone', () => {
    const tree = { type: 'root', children: [{ type: 'link', url: 'x', children: [{ type: 'text', value: '[1]' }] }] }
    remarkCitations([1, 2, 3])(tree)
    expect(tree.children[0]!.children).toEqual([{ type: 'text', value: '[1]' }])
  })
})
