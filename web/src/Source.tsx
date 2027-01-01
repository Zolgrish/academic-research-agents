import { useEffect, useRef, type ReactNode, type RefObject } from 'react'
import { CloseIcon } from './icons'
import type { Fact } from './library'

const DESKTOP = '(min-width: 900px)'

export const BY_AI = 'These notes and scores were written by the AI, they are not quotes.'

export type Source = {
  number: number
  line: number | 'trunk' // colour of the plate, see style.css
  label: string
  title: string
  authors: string
  facts: Fact[]
  note: string
  link: string | null
}

function SourceCard({ source }: { source: Source }) {
  return (
    <div className="overflow-hidden rounded-lg border border-rule">
      <div className={`plate line-${source.line}`} aria-live="polite">
        <p>{source.label}</p>
        <h2 className="mt-1 text-[1.1875rem] leading-tight font-extrabold text-balance wrap-anywhere">{source.title}</h2>
      </div>
      <div className="grid gap-3 p-4 wrap-anywhere">
        {source.authors && <p className="text-quiet">{source.authors}</p>}
        <dl className="grid gap-3 empty:hidden">
          {source.facts.map(([name, text]) => (
            <div key={name}>
              <dt className="font-extrabold">{name}</dt>
              <dd className="whitespace-pre-line">{typeof text === 'string' ? text : <ul className="list-disc pl-5">{text.map((t) => <li key={t}>{t}</li>)}</ul>}</dd>
            </div>
          ))}
        </dl>
        <p className="text-quiet">{source.note}</p>
        {source.link && <a className="link justify-self-start" href={source.link} target="_blank" rel="noreferrer">Read the paper on arXiv</a>}
      </div>
    </div>
  )
}

/** The sheet that shows a source on small screens. open() does nothing where the panel is visible. */
export function useSheet() {
  const sheet = useRef<HTMLDialogElement>(null)
  // A sheet left open would cover the page after the window is widened
  useEffect(() => {
    const query = matchMedia(DESKTOP)
    const close = () => sheet.current?.close()
    query.addEventListener('change', close)
    return () => query.removeEventListener('change', close)
  }, [])
  const open = () => { if (!matchMedia(DESKTOP).matches) sheet.current?.showModal() }
  return { sheet, open }
}

/** One source, beside the text or in a sheet. The parent is a grid with two columns from 900px. */
export function SourcePanel({ sheet, source, name, children }: { sheet: RefObject<HTMLDialogElement | null>; source: Source; name: string; children?: ReactNode }) {
  return (
    <>
      <aside aria-label={name} className="sticky top-[calc(var(--banner)+1.5rem)] hidden max-h-[calc(100vh-var(--banner)-3rem)] overflow-y-auto min-[900px]:block">
        <SourceCard source={source} />
        {children}
      </aside>
      <dialog ref={sheet} className="sheet" aria-label={source.label} onClick={(e) => e.target === e.currentTarget && e.currentTarget.close()}>
        <form method="dialog" className="flex justify-end p-2">
          <button className="grid size-11 place-items-center rounded-lg" aria-label="Close"><CloseIcon /></button>
        </form>
        <div className="px-4 pb-6"><SourceCard source={source} /></div>
      </dialog>
    </>
  )
}
