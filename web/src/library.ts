/** The paper library and the answers written from it. Nothing here knows about React. */

export type StoredPaper = {
  id: string // arXiv id with "_" for "."
  document: string // the analysis as "Name:\ntext" blocks
  title: string
  authors: string
  year: number // this and the scores are 0 when unknown
  paper_type: string
  novelty_score: number
  relevance_score: number
}

export type AnswerSource = { number: number; id: string | null; title: string; year: number | string; authors: string; similarity: number }
export type Answer = { answer: string; sources: AnswerSource[]; error: boolean }

export type Fact = [name: string, text: string | string[]]

const SHOWN: Record<string, string> = {
  'One Sentence Summary': 'In short', 'Research Problem': 'Problem', 'Core Method': 'Method', 'Datasets': 'Datasets',
  'Evaluation Metrics': 'Metrics', 'Main Results': 'Main results', 'Strengths': 'Strengths', 'Limitations': 'Possible limitations', 'Applications': 'Applications',
}
const BLOCKS = [...Object.keys(SHOWN), 'Title', 'Authors', 'Venue', 'Year', 'Paper Type', 'Motivation', 'Key Components', 'Technical Details', 'Conclusions']

/** The notes of a stored paper, without what its card already shows. */
export function paperFacts(document: string): Fact[] {
  const [, ...parts] = document.split(new RegExp(`^(${BLOCKS.join('|')}):\\n`, 'm'))
  const facts: Fact[] = []
  for (let i = 0; i < parts.length; i += 2) {
    const name = SHOWN[parts[i]!]
    const text = parts[i + 1]!.trim()
    if (name && text && text !== 'N/A') facts.push([name, text])
  }
  return facts
}

export function arxivLink(id: string): string | null {
  const match = id.match(/^(\d{4})[._](\d{4,5}(?:v\d+)?)$/)
  return match && `https://arxiv.org/abs/${match[1]}.${match[2]}`
}

const plain = (text: string) => text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/** Newest first. Every word has to appear somewhere in the title, the authors or the notes. */
export function filterPapers(papers: StoredPaper[], text: string, type: string): StoredPaper[] {
  const words = plain(text).split(/\s+/).filter(Boolean)
  return papers
    .filter((p) => {
      const content = plain(`${p.title} ${p.authors} ${p.year} ${p.document}`)
      return (!type || p.paper_type === type) && words.every((word) => content.includes(word))
    })
    .sort((a, b) => b.year - a.year)
}

/** Takes the finished server-sent events off a buffer. The rest waits for the next chunk. */
export function takeEvents(buffer: string): { events: { event: string; data: unknown }[]; rest: string } {
  const blocks = buffer.split(/\r?\n\r?\n/)
  const rest = blocks.pop()!
  const events = blocks.flatMap((block) => {
    const field = (name: string) => block.match(new RegExp(`^${name}: ?(.*)$`, 'm'))?.[1]
    const data = field('data')
    return data === undefined ? [] : [{ event: field('event') ?? 'message', data: JSON.parse(data) as unknown }]
  })
  return { events, rest }
}
