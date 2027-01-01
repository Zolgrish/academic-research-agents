import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter, Link, Route, Routes, useParams } from 'react-router'
import { Home } from './pages/Home'
import { RunPage } from './pages/RunPage'
import './style.css'

const KeyedRunPage = () => <RunPage key={useParams().id} />

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <HashRouter>
      <header className="bg-ink text-white">
        <div className="page flex items-center py-3.5">
          <Link to="/" className="text-lg font-extrabold">Academic Research Agents</Link>
        </div>
      </header>
      <Routes>
        <Route path="/runs/:id" element={<KeyedRunPage />} />
        <Route path="*" element={<Home />} />
      </Routes>
    </HashRouter>
  </StrictMode>,
)
