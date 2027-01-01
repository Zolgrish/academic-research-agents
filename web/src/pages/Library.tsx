import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { ApiError, DEMO, OFFLINE, deletePapers, listPapers } from '../api'
import { arxivLink, filterPapers, paperFacts, type StoredPaper } from '../library'
import { BY_AI, SourcePanel, useSheet, type Source } from '../Source'

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
const count = (n: number) => `${n} ${n === 1 ? 'paper' : 'papers'}`

const toSource = (p: StoredPaper): Source => ({
  number: 0,
  line: 'trunk',
  label: [capital(p.paper_type) || 'Paper', p.year || null].filter(Boolean).join(', '),
  title: p.title,
  authors: p.authors,
  facts: paperFacts(p.document),
  note: (p.novelty_score ? `Novelty ${p.novelty_score}/10. ` : '') + BY_AI,
  link: arxivLink(p.id),
})

export function Library() {
  const [papers, setPapers] = useState<StoredPaper[] | null>(null)
  const [offline, setOffline] = useState(false)
  const [text, setText] = useState('')
  const [type, setType] = useState('')
  const [selected, setSelected] = useState('')
  const { sheet, open } = useSheet()

  const load = () => listPapers().then(setPapers, () => setOffline(true))
  useEffect(() => {
    document.title = 'Library, Academic Research Agents'
    load()
  }, [])

  const shown = filterPapers(papers ?? [], text, type)
  const paper = shown.find((p) => p.id === selected) ?? shown[0]
  const types = [...new Set(papers?.map((p) => p.paper_type).filter(Boolean))].sort()

  return (
    <main>
      <div className="bg-ground">
        <div className="page py-8">
          <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-3">
            <div>
              <h1 className="text-[1.875rem] leading-tight font-extrabold tracking-tight">Library</h1>
              <p className="mt-1 max-w-[62ch] text-quiet">{DEMO ? 'The papers of the recorded runs, with the notes the agents took.' : 'Every paper the agents have read, with their notes. Ask answers from these papers.'}</p>
            </div>
            {!DEMO && !!papers?.length && <DeleteAll total={papers.length} onDeleted={load} />}
          </div>
          {!!papers?.length && (
            <div className="mt-5 flex flex-col gap-3 min-[600px]:flex-row min-[600px]:items-end">
              <label className="min-w-0 flex-1 font-semibold min-[600px]:max-w-[26rem]">Filter by title, author or notes
                <input type="search" value={text} onChange={(e) => setText(e.target.value)} className="field mt-1 w-full" />
              </label>
              <label className="font-semibold">Type
                <select value={type} onChange={(e) => setType(e.target.value)} className="field mt-1 block w-full">
                  <option value="">All types</option>
                  {types.map((t) => <option key={t} value={t}>{capital(t)}</option>)}
                </select>
              </label>
              <p role="status" className="text-quiet tabular-nums min-[600px]:pb-2.5">{shown.length === papers.length ? count(papers.length) : `${shown.length} of ${count(papers.length)}`}</p>
            </div>
          )}
        </div>
      </div>
      <div className="page py-8">
        {offline && <p role="alert" className="max-w-[62ch] font-semibold">{OFFLINE}</p>}
        {!offline && !papers && <p role="status" className="text-quiet">Opening the library…</p>}
        {papers?.length === 0 && <p className="text-lg">The library is empty. <Link to="/" className="link">Start a run</Link>, and the papers it reads are kept here.</p>}
        {!!papers?.length && !paper && (
          <p className="text-lg">No paper matches. <button type="button" className="link" onClick={() => { setText(''); setType('') }}>Clear the filter</button></p>
        )}
        {paper && (
          <div className="grid grid-cols-1 items-start gap-11 min-[900px]:grid-cols-[minmax(0,1fr)_360px]">
            <table className="papers">
              <caption className="sr-only">Papers, newest first. Choose a title to read the notes.</caption>
              <thead>
                <tr><th scope="col">Paper</th><th scope="col">Year</th><th scope="col" className="wide">Type</th><th scope="col" className="wide">Novelty</th></tr>
              </thead>
              <tbody>
                {shown.map((p) => (
                  <tr key={p.id} className={p === paper ? 'chosen' : undefined} onClick={() => { setSelected(p.id); open() }}>
                    <td><button type="button" aria-pressed={p === paper} className="text-left font-semibold wrap-anywhere">{p.title}</button><p className="text-quiet wrap-anywhere">{p.authors}</p></td>
                    <td>{p.year || 'Unknown'}</td>
                    <td className="wide">{capital(p.paper_type)}</td>
                    <td className="wide">{p.novelty_score ? `${p.novelty_score}/10` : 'None'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <SourcePanel sheet={sheet} source={toSource(paper)} name="Notes on the chosen paper" />
          </div>
        )}
      </div>
    </main>
  )
}

function DeleteAll({ total, onDeleted }: { total: number; onDeleted: () => Promise<void> }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  async function remove() {
    setBusy(true)
    setProblem('')
    try {
      await deletePapers()
      dialog.current?.close()
      await onDeleted()
    } catch (error) {
      setProblem(!(error instanceof ApiError) ? OFFLINE : error.status === 409
        ? 'A run or a question is using the library. Try again when it is finished.'
        : 'The library could not be deleted. The terminal window of the server has the details.')
    }
    setBusy(false)
  }

  return (
    <>
      <button type="button" className="button-quiet" onClick={() => { setProblem(''); dialog.current?.showModal() }}>Delete all papers</button>
      <dialog ref={dialog} className="confirm" aria-labelledby="confirm-title">
        <h2 id="confirm-title" className="text-xl font-extrabold">Delete {total === 1 ? 'the only paper' : `all ${total} papers`}?</h2>
        <p className="mt-2">The notes on {total === 1 ? 'this paper are' : 'these papers are'} removed from the library, and Ask can no longer use them. Finished reviews stay. This cannot be undone.</p>
        <p role="alert" className="mt-3 font-semibold empty:hidden">{problem}</p>
        <div className="mt-5 flex flex-wrap justify-end gap-3">
          <button type="button" autoFocus className="button-quiet" onClick={() => dialog.current?.close()}>Keep them</button>
          <button type="button" className="button min-h-11 px-4" disabled={busy} onClick={remove}>{busy ? 'Deleting…' : `Delete ${count(total)}`}</button>
        </div>
      </dialog>
    </>
  )
}
