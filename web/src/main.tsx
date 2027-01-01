import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter, Link, Route, Routes, useLocation, useParams } from 'react-router'
import { DEMO } from './api'
import { Ask, RecordedAsk, useExchanges } from './pages/Ask'
import { Home } from './pages/Home'
import { Library } from './pages/Library'
import { RunPage } from './pages/RunPage'
import './style.css'

const REPO = 'https://github.com/Zolgrish/academic-research-agents'

const KeyedRunPage = () => <RunPage key={useParams().id} />

function App() {
  const exchanges = useExchanges()
  const { pathname } = useLocation()
  const here = pathname === '/ask' || pathname === '/library' ? pathname : '/' // a run belongs to Research
  return (
    <>
      {DEMO && (
        <div className="banner">
          <p className="page"><b>{pathname.startsWith('/runs/') ? 'Recorded run. Playback is sped up.' : pathname === '/ask' ? 'Recorded answers. No model is running.' : 'Demo with recorded runs. Nothing runs live here.'}</b> <a className="link whitespace-nowrap" href={REPO} target="_blank" rel="noreferrer">Code on GitHub</a></p>
        </div>
      )}
      <header className="bg-ink text-white">
        <div className="page flex flex-wrap items-center justify-between gap-x-8 py-1.5">
          <Link to="/" className="py-2 text-lg font-extrabold">Academic Research Agents</Link>
          <nav aria-label="Pages" className="-mx-3 flex">
            {[['/', 'Research'], ['/ask', 'Ask'], ['/library', 'Library']].map(([to, name]) => (
              <Link key={to} to={to!} className="tab" aria-current={here === to ? 'page' : undefined}><span>{name}</span></Link>
            ))}
          </nav>
        </div>
      </header>
      <Routes>
        <Route path="/runs/:id" element={<KeyedRunPage />} />
        <Route path="/ask" element={DEMO ? <RecordedAsk /> : <Ask exchanges={exchanges} />} />
        <Route path="/library" element={<Library />} />
        <Route path="*" element={<Home />} />
      </Routes>
    </>
  )
}

if (DEMO) document.documentElement.classList.add('demo')
createRoot(document.getElementById('root')!).render(<StrictMode><HashRouter><App /></HashRouter></StrictMode>)
