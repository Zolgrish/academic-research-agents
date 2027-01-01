import { describe, expect, test } from 'vitest'
import { arxivLink, filterPapers, paperFacts, takeEvents, type StoredPaper } from './library'

const paper = (over: Partial<StoredPaper>): StoredPaper => ({
  id: '2401_00001', document: '', title: 'Graph RAG', authors: 'Lê Văn A, B C', year: 2024, paper_type: 'research', novelty_score: 8, relevance_score: 0, ...over,
})

describe('paperFacts', () => {
  const document = 'Title:\nA\n\nYear:\n2024\n\nOne Sentence Summary:\nIt helps.\n\nCore Method:\nTwo steps:\n\nfirst a graph, then text.\n\nDatasets:\nN/A\n\nLimitations:\nSlow'
  test('keeps the notes in reading order and drops what the card already shows', () => {
    expect(paperFacts(document)).toEqual([
      ['In short', 'It helps.'],
      ['Method', 'Two steps:\n\nfirst a graph, then text.'],
      ['Possible limitations', 'Slow'],
    ])
  })
  test('a document in an unknown shape gives no facts', () => {
    expect(paperFacts('just text')).toEqual([])
  })
})

test('arxivLink restores the dot that the database key replaced', () => {
  expect(arxivLink('2510_12323')).toBe('https://arxiv.org/abs/2510.12323')
  expect(arxivLink('0706_1754v2')).toBe('https://arxiv.org/abs/0706.1754v2')
  expect(arxivLink('my_paper')).toBeNull()
})

describe('filterPapers', () => {
  const papers = [paper({ id: 'a', year: 2020 }), paper({ id: 'b', title: 'Agents', year: 2025, paper_type: 'survey', document: 'Datasets:\nHotpotQA' })]
  const ids = (text: string, type = '') => filterPapers(papers, text, type).map((p) => p.id)
  test('newest first', () => expect(ids('')).toEqual(['b', 'a']))
  test('every word must match somewhere, in any case, with or without accents', () => {
    expect(ids('GRAPH le van')).toEqual(['a'])
    expect(ids('hotpotqa')).toEqual(['b'])
    expect(ids('graph hotpotqa')).toEqual([])
  })
  test('by type', () => expect(ids('', 'survey')).toEqual(['b']))
})

describe('takeEvents', () => {
  const stream = 'event: text\ndata: "Xin ch\u00e0o"\n\n: ping\n\nevent: result\ndata: {"answer":"a\\n\\nb"}\n\n'
  test('the same events come out wherever the stream is cut', () => {
    for (let cut = 0; cut <= stream.length; cut++) {
      const first = takeEvents(stream.slice(0, cut))
      const second = takeEvents(first.rest + stream.slice(cut))
      expect([...first.events, ...second.events]).toEqual([
        { event: 'text', data: 'Xin chào' }, { event: 'result', data: { answer: 'a\n\nb' } },
      ])
      expect(second.rest).toBe('')
    }
  })
})
