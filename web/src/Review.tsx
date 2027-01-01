import { useEffect, useMemo, useRef, useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { CloseIcon } from './icons'
import { remarkCitations, type Analysis, type Run } from './run'

const DESKTOP = '(min-width: 900px)'

/** The review with its sources beside it, or in a sheet on small screens. */
export function Review({ run }: { run: Run }) {
  const [selected, setSelected] = useState(1)
  const sheet = useRef<HTMLDialogElement>(null)
  const colors = run.analyses.map((a) => run.papers.find((p) => p.arxiv_id === a.arxiv_id)?.color ?? 0)
  const source = run.analyses[selected - 1]

  // A sheet left open would cover the page after the window is widened
  useEffect(() => {
    const query = matchMedia(DESKTOP)
    const close = () => sheet.current?.close()
    query.addEventListener('change', close)
    return () => query.removeEventListener('change', close)
  }, [])

  function open(number: number) {
    setSelected(number)
    if (!matchMedia(DESKTOP).matches) sheet.current?.showModal()
  }

  const count = run.analyses.length
  const colorKey = colors.join()
  const text = useMemo(() => (
    <Markdown
      remarkPlugins={[remarkGfm, [remarkCitations, count]]}
      components={{
        // The topic is already the page heading
        h1: ({ children }) => <h2>{children}</h2>,
        table: ({ children }) => <div className="scroller" tabIndex={0} role="region" aria-label="Comparison table, scrolls sideways"><table>{children}</table></div>,
        a: ({ href, children }) => {
          const number = Number(href?.match(/^#source-(\d+)$/)?.[1])
          if (!number) return <a href={href} target="_blank" rel="noreferrer">{children}</a>
          return <button type="button" className={`cite bullet line-${colors[number - 1]}`} data-source={number} aria-label={`Source ${number}`} onClick={() => open(number)}>{number}</button>
        },
      }}
    >
      {run.draft!.replace(/^\s*# .*\n/, '')}
    </Markdown>
  ), [run.draft, count, colorKey])

  return (
    <div className="grid grid-cols-1 items-start gap-11 min-[900px]:grid-cols-[minmax(0,1fr)_360px]">
      <article className="review" data-selected={selected}>{text}</article>
      {source && (
        <>
          <aside aria-label="Sources" className="sticky top-6 hidden max-h-[calc(100vh-3rem)] overflow-y-auto min-[900px]:block">
            <Source source={source} number={selected} color={colors[selected - 1]!} />
            {count > 1 && (
              <div className="mt-4 flex items-center gap-3">
                <span className="text-quiet">Sources</span>
                {run.analyses.map((a, i) => (
                  <button key={a.arxiv_id} type="button" className={`cite bullet line-${colors[i]}`} aria-label={`Source ${i + 1}`} aria-pressed={selected === i + 1} onClick={() => setSelected(i + 1)}>{i + 1}</button>
                ))}
              </div>
            )}
          </aside>
          <dialog ref={sheet} className="sheet" aria-label={`Source ${selected}`} onClick={(e) => e.target === e.currentTarget && e.currentTarget.close()}>
            <form method="dialog" className="flex justify-end p-2">
              <button className="grid size-11 place-items-center rounded-lg" aria-label="Close"><CloseIcon /></button>
            </form>
            <div className="px-4 pb-6"><Source source={source} number={selected} color={colors[selected - 1]!} /></div>
          </dialog>
        </>
      )}
      <style>{`.review .cite[data-source="${selected}"]{box-shadow:0 0 0 1px #fff,0 0 0 3px var(--color-ink)}`}</style>
    </div>
  )
}

const present = (text?: string) => (text && text !== 'N/A' ? text : null)

function Source({ source, number, color }: { source: Analysis; number: number; color: number }) {
  const { title, authors = [], year } = source.metadata
  const limitations = source.critical_analysis?.limitations ?? []
  const fields: [string, string | null][] = [
    ['In short', present(source.one_sentence_summary)],
    ['Method', present(source.methodology?.core_method)],
    ['Main results', present(source.key_findings?.main_results)],
  ]
  return (
    <div className="overflow-hidden rounded-lg border border-rule">
      <div className={`plate line-${color}`} aria-live="polite">
        <p>Source {number}{year && `, ${year}`}</p>
        <h2 className="mt-1 text-[1.1875rem] leading-tight font-extrabold text-balance">{title}</h2>
      </div>
      <div className="grid gap-3 p-4">
        <p className="text-quiet">{authors.slice(0, 3).join(', ')}{authors.length > 3 && ' and others'}</p>
        <dl className="grid gap-3">
          {fields.map(([name, text]) => text && <div key={name}><dt className="font-extrabold">{name}</dt><dd>{text}</dd></div>)}
          {limitations.length > 0 && (
            <div><dt className="font-extrabold">Possible limitations</dt><dd><ul className="list-disc pl-5">{limitations.map((l) => <li key={l}>{l}</li>)}</ul></dd></div>
          )}
        </dl>
        <p className="text-quiet">
          {source.relevance_score != null && `Relevance ${source.relevance_score}/10. `}
          {source.novelty_score != null && `Novelty ${source.novelty_score}/10. `}
          These notes and scores were written by the AI, they are not quotes.
        </p>
        <a className="link justify-self-start" href={`https://arxiv.org/abs/${source.arxiv_id}`} target="_blank" rel="noreferrer">Read the paper on arXiv</a>
      </div>
    </div>
  )
}
