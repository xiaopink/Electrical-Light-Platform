import { useEffect, useState } from 'react'

const API = '/api'

export default function ModuleList({ onSelect }) {
  const [data, setData] = useState({ total: 0, items: [] })
  const [categories, setCategories] = useState([])
  const [keepers, setKeepers] = useState([])
  const [q, setQ] = useState('')
  const [cat, setCat] = useState('')
  const [keeper, setKeeper] = useState('')

  const load = () => {
    const p = new URLSearchParams()
    if (q) p.set('q', q)
    if (cat) p.set('category', cat)
    if (keeper) p.set('keeper', keeper)
    fetch(`${API}/modules?${p}`).then(r => r.json()).then(setData)
  }

  useEffect(() => { load(); fetch(`${API}/modules/categories`).then(r => r.json()).then(setCategories); fetch(`${API}/modules/keepers`).then(r => r.json()).then(setKeepers); }, [])
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t) }, [q, cat, keeper])

  const sum = { words: data.items.reduce((a, x) => a + (x.words || 0), 0), images: data.items.reduce((a, x) => a + (x.images || 0), 0), size: data.items.reduce((a, x) => a + (x.size_kb || 0), 0) }

  return (
    <div>
      <div className="card glass-top">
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
      <div className="card glass-top" style={{ padding: 0, overflow: 'hidden' }}>
        <table>
          <thead>
            <tr><th>序号</th><th>模块名称</th><th>分类</th><th>维护人</th><th>更新日期</th><th>字数</th><th>图片</th><th>表格</th><th>大小</th><th>操作</th></tr>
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
                <td>{m.tables}</td>
                <td>{(m.size_kb / 1024).toFixed(1)}MB</td>
                <td><button className="icon-btn" title="更新模块 / 查看详情" onClick={e => { e.stopPropagation(); onSelect(m.name) }}>✎ 更新</button></td>
              </tr>
            ))}
            {data.items.length === 0 && <tr><td colSpan={10} className="muted" style={{ textAlign: 'center', padding: 20 }}>无匹配模块</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}
