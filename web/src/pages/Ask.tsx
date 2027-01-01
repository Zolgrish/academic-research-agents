import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { ApiError, OFFLINE, ask, getActiveRun, listAnswers, listPapers, type RecordedAnswer } from '../api'
import { arxivLink, paperFacts, type AnswerSource, type StoredPaper } from '../library'
import { Cited } from '../Review'
import { BY_AI, type Source } from '../Source'

type Exchange = { id: number; question: string; topK: number; state: 'writing' | 'done' | 'failed'; text: string; sources: AnswerSource[] }

const EXAMPLES = ['Which methods do the papers compare?', 'What limitations come up most often?', 'Which datasets are used for evaluation?']

const KEY = 'questions'

/** The questions of this tab, newest first. Kept above the pages, so an answer goes on while another page is open. */
export function useExchanges() {
  const [list, setList] = useState<Exchange[]>(() => JSON.parse(sessionStorage.getItem(KEY) ?? '[]'))
  useEffect(() => sessionStorage.setItem(KEY, JSON.stringify(list.filter((e) => e.state === 'done'))), [list])

  function start(question: string, topK: number) {
    const id = Date.now()
    const change = (over: Partial<Exchange>) => setList((all) => all.map((e) => (e.id === id ? { ...e, ...over } : e)))
    setList((all) => [{ id, question, topK, state: 'writing', text: '', sources: [] }, ...all])
    ask(question, topK, (text) => change({ text })).then(
      ({ answer, sources, error }) => change(error ? { state: 'failed', text: answer.replace(/^❌\s*/, '') } : { state: 'done', text: answer, sources }),
      (error) => change({
        state: 'failed',
        text: !(error instanceof ApiError) ? 'The connection to the server was lost before the answer was finished.'
          : error.status === 409 ? 'The GPU is busy with a run or another question. Ask again when it is finished.'
          : 'The question could not be answered. The terminal window of the server has the details.',
      }),
    )
  }
  const remove = (id: number) => setList((all) => all.filter((e) => e.id !== id))
  return { list, start, remove, clear: () => setList([]) }
}

export function Ask({ exchanges: { list, start, remove, clear } }: { exchanges: ReturnType<typeof useExchanges> }) {
  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(3)
  const [papers, setPapers] = useState<StoredPaper[] | null>(null)
  const [activeRun, setActiveRun] = useState<string | null>(null)
  const [offline, setOffline] = useState(false)
  const writing = list.some((e) => e.state === 'writing')

  useEffect(() => {
    document.title = 'Ask, Academic Research Agents'
    const check = () => getActiveRun().then((run) => { setActiveRun(run); setOffline(false) }, () => setOffline(true))
    check()
    const timer = setInterval(check, 5000)
    return () => clearInterval(timer)
  }, [])
  // A run that has just ended has added its papers
  useEffect(() => { if (!offline) listPapers().then(setPapers, () => {}) }, [activeRun, offline])

  const locked = offline || !!activeRun || papers?.length === 0
  function submit(event: FormEvent) {
    event.preventDefault()
    if (locked || writing || !question.trim()) return
    start(question.trim(), topK)
    setQuestion('')
  }

  return (
    <main>
      <div className="bg-ground">
        <form onSubmit={submit} className="page py-8">
          <h1 className="text-[1.875rem] leading-tight font-extrabold tracking-tight"><label htmlFor="question">Ask the papers in the library</label></h1>
          <p id="how" className="mt-1 max-w-[62ch] text-quiet">The local model answers from the papers the agents have read and cites them. It does not remember earlier questions, so ask each one in full.</p>
          <textarea id="question" rows={2} maxLength={2000} value={question} disabled={locked} aria-describedby="how locked"
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
              e.preventDefault()
              e.currentTarget.form!.requestSubmit()
            }}
            className="field mt-4 block w-full max-w-[46rem] resize-y py-2.5 text-lg" />
          <div className="mt-3 flex max-w-[46rem] flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2.5 font-semibold">Papers to use
              <select value={topK} disabled={locked} onChange={(e) => setTopK(Number(e.target.value))} className="field">
                {Array.from({ length: 10 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
              </select>
            </label>
            <button className="button h-11 px-6" disabled={locked || writing}>{writing ? 'Answering…' : 'Ask'}</button>
          </div>
          <p id="locked" role="status" className="mt-3 max-w-[62ch] font-semibold empty:hidden">
            {offline ? OFFLINE
              : activeRun ? <>A run is using the GPU, so questions have to wait until it is finished. <Link to={`/runs/${activeRun}`} className="link">Follow the run</Link></>
              : papers?.length === 0 ? <>The library is empty. <Link to="/" className="link">Start a run</Link> first, and ask about the papers it reads.</> : null}
          </p>
          {!locked && list.length === 0 && (
            <p className="mt-4 flex flex-wrap items-baseline gap-x-5 gap-y-1">
              <span className="text-quiet">Try</span>
              {EXAMPLES.map((example) => <button key={example} type="button" className="link py-1 text-left" onClick={() => { setQuestion(example); document.getElementById('question')!.focus() }}>{example}</button>)}
            </p>
          )}
        </form>
      </div>
      <div className="page py-8">
        {list.length > 0 && (
          <div className="mb-6 flex items-center justify-between gap-4">
            <p className="text-quiet">Newest first. Kept until you close this tab.</p>
            <button type="button" className="button-quiet" disabled={writing} onClick={clear}>Clear questions</button>
          </div>
        )}
        <div className="grid grid-cols-1 gap-12">
          {list.map((e) => <Answered key={e.id} exchange={e} papers={papers} retry={locked || writing ? null : () => { remove(e.id); start(e.question, e.topK) }} />)}
        </div>
      </div>
    </main>
  )
}

/** The demo has no model to ask, so it shows questions that were answered before. */
export function RecordedAsk() {
  const [answers, setAnswers] = useState<RecordedAnswer[] | null>(null)
  const [papers, setPapers] = useState<StoredPaper[] | null>(null)
  const [chosen, setChosen] = useState(0)
  const [problem, setProblem] = useState('')
  useEffect(() => {
    document.title = 'Ask, Academic Research Agents'
    Promise.all([listAnswers().then(setAnswers), listPapers().then(setPapers)]).catch(() => setProblem(OFFLINE))
  }, [])
  const answer = answers?.[chosen]
  return (
    <main>
      <div className="bg-ground">
        <div className="page py-8">
          <h1 className="text-[1.875rem] leading-tight font-extrabold tracking-tight">Ask the papers in the library</h1>
          <p className="mt-1 max-w-[62ch] text-quiet">In the app you type your own question, and a local model answers it from the papers the agents have read. This demo has the answers to these questions.</p>
          <ul className="mt-4 grid max-w-[46rem] gap-2">
            {answers?.map(({ question }, i) => (
              <li key={question}><button type="button" aria-pressed={i === chosen} className="choice" onClick={() => setChosen(i)}>{question}</button></li>
            ))}
          </ul>
          <p role="alert" className="mt-3 font-semibold empty:hidden">{problem}</p>
        </div>
      </div>
      <div className="page py-8">
        {answer && <Answered key={chosen} exchange={{ id: chosen, question: answer.question, topK: 3, state: 'done', text: answer.answer, sources: answer.sources }} papers={papers} retry={null} />}
      </div>
    </main>
  )
}

function Answered({ exchange: { question, state, text, sources }, papers, retry }: { exchange: Exchange; papers: StoredPaper[] | null; retry: (() => void) | null }) {
  const cards = useMemo(() => sources.map((s): Source => {
    const paper = papers?.find((p) => p.id === s.id)
    return {
      number: s.number,
      line: 'trunk',
      label: `Source ${s.number}${s.year ? `, ${s.year}` : ''}`,
      title: s.title,
      authors: s.authors,
      facts: paper ? paperFacts(paper.document) : [],
      note: `Match with the question ${s.similarity}/10. ${paper ? BY_AI : papers ? 'This paper is no longer in the library.' : ''}`,
      link: s.id ? arxivLink(s.id) : null,
    }
  }), [sources, papers])
  return (
    <section>
      <h2 className="mb-3 max-w-[46rem] text-2xl leading-tight font-extrabold whitespace-pre-line wrap-anywhere">{question}</h2>
      {state === 'writing' && <p role="status" className="mb-3 text-quiet">{text ? 'Writing the answer. Its sources appear when it is finished.' : 'Finding papers and loading the model. This can take half a minute.'}</p>}
      {state === 'failed' ? (
        <div role="alert">
          <p className="max-w-[62ch] font-semibold">{text}</p>
          <button type="button" className="button-quiet mt-3" disabled={!retry} onClick={retry ?? undefined}>Ask again</button>
        </div>
      ) : <Cited text={text} sources={cards} />}
    </section>
  )
}
