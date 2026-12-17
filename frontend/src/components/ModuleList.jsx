import { useEffect, useState } from 'react'
import { formatFileSize } from '../fileSize'
import AddModuleDialog from './AddModuleDialog'
import DeleteModuleDialog from './DeleteModuleDialog'

const API = '/api'

export default function ModuleList({ source = '', sourceName = '模块库', sourceAvailable = true, onSelect }) {
  const [data, setData] = useState({ total: 0, items: [] })
  const [categories, setCategories] = useState([])
  const [keepers, setKeepers] = useState([])
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [keeper, setKeeper] = useState('')
  const [refreshTick, setRefreshTick] = useState(0)
  const [adding, setAdding] = useState(false)
  const [pendingDelete, setPendingDelete] = useState(null)
  const [notice, setNotice] = useState('')

  useEffect(() => {
    let cancelled = false
    let inFlight = false
    const p = new URLSearchParams()
    if (source) p.set('source', source)
    if (q) p.set('q', q)
    if (cat) p.set('category', cat)
    if (keeper) p.set('keeper', keeper)
    const meta = new URLSearchParams()
    if (source) meta.set('source', source)
    const load = () => {
      if (inFlight) return
      inFlight = true
      Promise.all([
        fetch(`${API}/modules?${p}`, { cache: 'no-store' }).then(r => r.json()),
        fetch(`${API}/modules/categories?${meta}`, { cache: 'no-store' }).then(r => r.json()),
        fetch(`${API}/modules/keepers?${meta}`, { cache: 'no-store' }).then(r => r.json()),
      ]).then(([moduleData, categoryData, keeperData]) => {
        if (cancelled) return
        const nextCategories = Array.isArray(categoryData) ? categoryData : []
        const nextKeepers = Array.isArray(keeperData) ? keeperData : []
        setData(moduleData)
        setCategories(nextCategories)
        setKeepers(nextKeepers)
        setCat(prev => (prev && !nextCategories.includes(prev) ? '' : prev))
        setKeeper(prev => (prev && !nextKeepers.includes(prev) ? '' : prev))
      }).catch(() => { /* 保留上次成功同步的数据 */ }).finally(() => { inFlight = false })
    }
    const delay = setTimeout(load, q ? 300 : 0)
    const syncTimer = setInterval(load, 5000)
    const onFocus = () => load()
    const onVisibility = () => { if (document.visibilityState === 'visible') load() }
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      cancelled = true
      clearTimeout(delay)
      clearInterval(syncTimer)
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [q, cat, keeper, source, refreshTick])

  const sum = { words: data.items.reduce((a, x) => a + (x.words || 0), 0), images: data.items.reduce((a, x) => a + (x.images || 0), 0), size: data.items.reduce((a, x) => a + (x.size_kb || 0), 0) }

  const handleAdded = data => {
    const m = data?.module
    setAdding(false)
    setNotice(m ? `已新增模块「${m.name}」，文件 ${m.file} 已上传` : '模块已新增')
    setRefreshTick(x => x + 1)
  }

  const handleDeleted = data => {
    const name = pendingDelete?.name || data?.name || ''
    setPendingDelete(null)
    setNotice(`已删除模块「${name}」，原文件已归档到模块库备份`)
    setRefreshTick(x => x + 1)
  }

  return (
    <div>
      <div className="card glass-top">
        <div className="library-head">
          <div className="source-banner">
            <b>{sourceName}</b>
            {sourceAvailable === false && <span className="source-offline">当前来源不可访问（网盘未连接）——已展示最近一次同步结果或空列表</span>}
          </div>
          <button
            type="button" className="btn add-module-btn"
            disabled={sourceAvailable === false}
            title={sourceAvailable === false ? '当前来源不可访问，无法新增模块' : `向${sourceName}上传并新增模块`}
            onClick={() => { setNotice(''); setAdding(true) }}
          >＋ 新增模块</button>
        </div>
        {notice && <div className="success-note library-notice">✓ {notice}</div>}
        <div className="filters">
          <input placeholder="搜索模块名称…" value={q} onChange={e => setQ(e.target.value)} style={{ width: 260 }} />
          <select value={cat} onChange={e => setCat(e.target.value)}>
            <option value="">全部分类</option>
            {categories.map(c => <option key={c} value={c}>{c}</option>)}
          </select>
          <select value={keeper} onChange={e => setKeeper(e.target.value)}>
            <option value="">全部维护人</option>
            {keepers.map(k => <option key={k} value={k}>{k}</option>)}
          </select>
        </div>
        <div className="stats">
          <span>模块 <b>{data.total}</b></span>
          <span>字数 <b>{sum.words.toLocaleString()}</b></span>
          <span>图片 <b>{sum.images}</b></span>
          <span>体积 <b>{(sum.size / 1024).toFixed(1)} MB</b></span>
        </div>
      </div>
      <div className="card glass-top" style={{ padding: 0 }}>
        <table>
          <thead>
            <tr><th>序号</th><th>模块名称</th><th>分类</th><th>维护人</th><th>更新日期</th><th>字数</th><th>图片</th><th>文件容量</th><th>操作</th></tr>
          </thead>
          <tbody>
            {data.items.map((m, i) => (
              <tr key={m.id} className="row" onClick={() => onSelect(m.name)}>
                <td className="seq">{i + 1}</td>
                <td><b>{m.name}</b></td>
                <td><span className="badge">{m.category}</span></td>
                <td>{m.keeper || '—'}</td>
                <td>{m.updated_at}</td>
                <td>{m.words}</td>
                <td>{m.images}</td>
                <td className="no-break">{formatFileSize(m.size_kb)}</td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="icon-btn" title="更新模块 / 查看详情" onClick={e => { e.stopPropagation(); onSelect(m.name) }}>✎ 更新</button>
                    <button
                      type="button" className="icon-btn danger" title="删除模块"
                      disabled={sourceAvailable === false}
                      onClick={e => { e.stopPropagation(); setNotice(''); setPendingDelete(m) }}
                    >删除</button>
                  </div>
                </td>
              </tr>
            ))}
            {data.items.length === 0 && <tr><td colSpan={9} className="muted" style={{ textAlign: 'center', padding: 20 }}>无匹配模块</td></tr>}
          </tbody>
        </table>
      </div>
      {adding && (
        <AddModuleDialog
          source={source} sourceName={sourceName} categories={categories} keepers={keepers}
          onClose={() => setAdding(false)} onAdded={handleAdded}
        />
      )}
      {pendingDelete && (
        <DeleteModuleDialog
          moduleName={pendingDelete.name} source={source} sourceName={sourceName}
          onClose={() => setPendingDelete(null)} onDeleted={handleDeleted}
        />
      )}
    </div>
  )
}
