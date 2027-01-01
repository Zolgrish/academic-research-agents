import { useId, useMemo, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { remarkCitations, type Run } from './run'
import { BY_AI, SourcePanel, useSheet, type Source } from './Source'

/** Text with its sources beside it. A citation opens the source it names. */
export function Cited({ text, sources }: { text: string; sources: Source[] }) {
  const [selected, setSelected] = useState<number | null>(null)
  const { sheet, open } = useSheet()
  const id = useId()
  const source = sources.find((s) => s.number === selected) ?? sources[0]

  const lines = sources.map((s) => `${s.number}:${s.line}`).join()
  const content = useMemo(() => (
    <Markdown
      remarkPlugins={[remarkGfm, [remarkCitations, sources.map((s) => s.number)]]}
      components={{
        // The page already has its heading
        h1: ({ children }) => <h2>{children}</h2>,
        table: ({ children }) => <div className="scroller" tabIndex={0} role="region" aria-label="Table, scrolls sideways"><table>{children}</table></div>,
        a: ({ href, children }) => {
          const number = Number(href?.match(/^#source-(\d+)$/)?.[1])
          if (!number) return <a href={href} target="_blank" rel="noreferrer">{children}</a>
          const line = sources.find((s) => s.number === number)?.line
          return <button type="button" className={`cite bullet line-${line}`} data-source={number} aria-label={`Source ${number}`} onClick={() => { setSelected(number); open() }}>{number}</button>
        },
      }}
    >
      {text}
    </Markdown>
  ), [text, lines])

  return (
    <div data-cited={id} className="grid grid-cols-1 items-start gap-x-11 gap-y-4 min-[900px]:grid-cols-[minmax(0,1fr)_360px]">
      <article className="review">{content}</article>
      {source && (
        <SourcePanel sheet={sheet} source={source} name="Sources">
          {sources.length > 1 && (
            <div className="mt-4 flex flex-wrap items-center gap-3 pb-1 pl-1">
              <span className="text-quiet">Sources</span>
              {sources.map((s) => (
                <button key={s.number} type="button" className={`cite bullet line-${s.line}`} aria-label={`Source ${s.number}`} aria-pressed={s === source} onClick={() => setSelected(s.number)}>{s.number}</button>
              ))}
            </div>
          )}
        </SourcePanel>
      )}
      {source && <style>{`[data-cited="${id}"] .review .cite[data-source="${source.number}"]{box-shadow:0 0 0 1px #fff,0 0 0 3px var(--color-ink)}`}</style>}
    </div>
  )
}

const present = (text?: string) => (text && text !== 'N/A' ? text : null)

/** The review, with each source in the colour of its line on the map. */
export function Review({ run }: { run: Run }) {
  const sources = useMemo(() => run.analyses.map((a, i): Source => {
    const { title, authors = [], year } = a.metadata
    const limitations = a.critical_analysis?.limitations ?? []
    return {
      number: i + 1,
      line: run.papers.find((p) => p.arxiv_id === a.arxiv_id)?.color ?? 0,
      label: `Source ${i + 1}${year ? `, ${year}` : ''}`,
      title,
      authors: authors.slice(0, 3).join(', ') + (authors.length > 3 ? ' and others' : ''),
      facts: ([
        ['In short', present(a.one_sentence_summary)],
        ['Method', present(a.methodology?.core_method)],
        ['Main results', present(a.key_findings?.main_results)],
        ['Possible limitations', limitations.length ? limitations : null],
      ] as const).flatMap(([name, text]) => (text ? [[name, text] as Source['facts'][number]] : [])),
      note: [a.relevance_score != null && `Relevance ${a.relevance_score}/10.`, a.novelty_score != null && `Novelty ${a.novelty_score}/10.`, BY_AI].filter(Boolean).join(' '),
      link: `https://arxiv.org/abs/${a.arxiv_id}`,
    }
  }), [run.analyses, run.papers])
  // The topic is already the page heading
  return <Cited text={run.draft!.replace(/^\s*# .*\n/, '')} sources={sources} />
}
