import { useEffect, useState } from 'react'
import ModuleList from './components/ModuleList'
import ModuleDetail from './components/ModuleDetail'
import FillView from './components/FillView'
import pkg from '../package.json'

const API = '/api'
const APP_VERSION = pkg.version

export default function App() {
  const [page, setPage] = useState('modules')
  const [selected, setSelected] = useState(null)
  const [health, setHealth] = useState(null)
  const [source, setSource] = useState(() => localStorage.getItem('module_source') || '')

  useEffect(() => {
    fetch(`${API}/health?source=${encodeURIComponent(source)}`).then(r => r.json()).then(setHealth).catch(() => setHealth({ status: '后端未启动' }))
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
        <span className="source-switch" role="group" aria-label="切换模块库来源">
          {(health?.sources || [{ id: 'local', name: '本地模块库' }, { id: 'cloud', name: '网盘模块库' }]).map(s => (
            <button key={s.id} type="button" className={`source-btn${source === s.id ? ' on' : ''}`} onClick={() => switchSource(s.id)}>
              {s.name}{s.available === false ? ' 🔌未连接' : ''}
            </button>
          ))}
        </span>
        <span className="sub">电网投标技术文件自动生成 · Step1 引擎 · 当前版本 <b style={{ color: "#7fe3ff" }}>v{APP_VERSION}</b>{health ? ` · 后端${health.status === 'ok' ? `已连接（${health.modules} 模块）` : '未连接'}` : ''}</span>
      </header>
      <main>
        {page === 'fill'
          ? <FillView source={source} />
          : selected
            ? <ModuleDetail name={selected} source={source} onBack={() => setSelected(null)} onRename={setSelected} />
            : <ModuleList source={source} sourceName={sourceName} sourceAvailable={sourceAvailable} onSelect={setSelected} />}
        <footer className="foot">
          <span>售前轻量化平台 <b>v{APP_VERSION}</b>{source ? ` · 当前来源：${sourceName}` : ''}</span>
        </footer>
    </main>
    </div>
  )
}
