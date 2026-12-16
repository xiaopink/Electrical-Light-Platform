import { useEffect, useState } from 'react'
import ModuleList from './components/ModuleList'
import ModuleDetail from './components/ModuleDetail'
import FillView from './components/FillView'
import pkg from '../package.json'

const API = '/api'
const APP_VERSION = pkg.version

function SourceIcon({ id }) {
  if (id === 'cloud') {
    return (
      <svg className="source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M7.4 18.5h9.2a4.4 4.4 0 0 0 .6-8.76A6.1 6.1 0 0 0 5.5 9.2a4.7 4.7 0 0 0 1.9 9.3Z" />
      </svg>
    )
  }
  return (
    <svg className="source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3.5" y="4" width="17" height="6.5" rx="2" />
      <rect x="3.5" y="13.5" width="17" height="6.5" rx="2" />
      <path d="M7 7.25h.01M7 16.75h.01M11 7.25h4M11 16.75h4" />
    </svg>
  )
}

export default function App() {
  const [page, setPage] = useState('modules')
  const [selected, setSelected] = useState(null)
  const [health, setHealth] = useState(null)
  const [source, setSource] = useState(() => localStorage.getItem('module_source') || 'local')

  useEffect(() => {
    let active = true
    fetch(`${API}/health?source=${encodeURIComponent(source)}`)
      .then(r => r.json())
      .then(data => {
        if (!active) return
        setHealth(data)
        if (data.source && data.source !== source) {
          localStorage.setItem('module_source', data.source)
          setSource(data.source)
        }
      })
      .catch(() => {
        if (active) setHealth({ status: '后端未启动' })
      })
    return () => { active = false }
  }, [source])

  const switchSource = id => {
    localStorage.setItem('module_source', id)
    setSource(id)
    setSelected(null)
  }

  const sourceName = (health?.sources || []).find(s => s.id === source)?.name || (source === 'cloud' ? '网盘模块库' : '本地模块库')
  const sourceAvailable = (health?.sources || []).find(s => s.id === source)?.available

  return (
    <div>
      <header className="top">
        <h1>售前轻量化平台</h1>
        <nav className="nav">
          <button className={page === 'modules' ? 'tab on' : 'tab'} onClick={() => setPage('modules')}>模块库</button>
          <button className={page === 'fill' ? 'tab on' : 'tab'} onClick={() => setPage('fill')}>一键成稿</button>
        </nav>
        <div className="source-switch" role="group" aria-label="切换模块库来源">
          {(health?.sources || [{ id: 'local', name: '本地模块库' }, { id: 'cloud', name: '网盘模块库' }]).map(s => (
            <button
              key={s.id}
              type="button"
              className={`source-btn${source === s.id ? ' on' : ''}`}
              aria-pressed={source === s.id}
              title={s.available === false ? `${s.name}（未连接）` : s.name}
              onClick={() => switchSource(s.id)}
            >
              <SourceIcon id={s.id} />
              <span>{s.name}</span>
              {s.available === false && (
                <span className="source-status"><span className="status-dot" />未连接</span>
              )}
            </button>
          ))}
        </div>
        <span className="sub">电网投标技术文件自动生成 · Step1 引擎 · 当前版本 <b style={{ color: "#7fe3ff" }}>v{APP_VERSION}</b>{health ? ` · 后端${health.status === 'ok' ? `已连接（${health.modules} 模块）` : '未连接'}` : ''}</span>
      </header>
      <main>
        {page === 'fill'
          ? <FillView source={source} />
          : selected
            ? <ModuleDetail name={selected} source={source} sourceName={sourceName} onBack={() => setSelected(null)} onRename={setSelected} onDeleted={() => setSelected(null)} />
            : <ModuleList key={source} source={source} sourceName={sourceName} sourceAvailable={sourceAvailable} onSelect={setSelected} />}
        <footer className="foot">
          <span>售前轻量化平台 <b>v{APP_VERSION}</b>{source ? ` · 当前来源：${sourceName}` : ''}</span>
        </footer>
    </main>
    </div>
  )
}
