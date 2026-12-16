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

  useEffect(() => {
    fetch(`${API}/health`).then(r => r.json()).then(setHealth).catch(() => setHealth({ status: '后端未启动' }))
  }, [])

  return (
    <div>
      <header className="top">
        <h1>售前轻量化平台</h1>
        <nav className="nav">
          <button className={page === 'modules' ? 'tab on' : 'tab'} onClick={() => setPage('modules')}>模块库</button>
          <button className={page === 'fill' ? 'tab on' : 'tab'} onClick={() => setPage('fill')}>一键成稿</button>
        </nav>
        <span className="sub">电网投标技术文件自动生成 · Step1 引擎 · 当前版本 <b style={{ color: "#7fe3ff" }}>v{APP_VERSION}</b>{health ? ` · 后端${health.status === 'ok' ? `已连接（${health.modules} 模块）` : '未连接'}` : ''}</span>
      </header>
      <main>
        {page === 'fill'
          ? <FillView />
          : selected
            ? <ModuleDetail name={selected} onBack={() => setSelected(null)} onRename={setSelected} />
            : <ModuleList onSelect={setSelected} />}
        <footer className="foot">
          <span>售前轻量化平台 <b>v{APP_VERSION}</b></span>
        </footer>
    </main>
    </div>
  )
}
