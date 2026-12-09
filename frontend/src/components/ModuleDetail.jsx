import { useEffect, useState } from 'react'

const API = '/api'

export default function ModuleDetail({ name, onBack }) {
  const [d, setD] = useState(null)
  const [form, setForm] = useState({ version: '', keeper: '', log: '', file: '' })
  const [msg, setMsg] = useState('')

  const load = () => fetch(`${API}/modules/${encodeURIComponent(name)}`).then(r => r.json()).then(setD)
  useEffect(() => { load() }, [name])

  const submit = async e => {
    e.preventDefault()
    if (!form.version.trim()) { setMsg('请填写版本号'); return }
    await fetch(`${API}/modules/${encodeURIComponent(name)}/versions`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(form),
    })
    setMsg('已提交 ✓')
    setForm({ version: '', keeper: '', log: '', file: '' })
    load()
  }

  if (!d) return <div className="card glass-top">加载中…</div>
  const m = d.module
  return (
    <div>
      <span className="back" onClick={onBack}>← 返回列表</span>
      <div className="card glass-top">
        <h2 style={{ marginTop: 0 }}>{m.name}</h2>
        <div className="filters">
          <span className="badge">{m.category}</span>
          <span>维护人：<b>{m.keeper || '—'}</b></span>
          <span>更新日期：<b>{m.updated_at}</b></span>
          <span>文件：{m.file}</span>
        </div>
        <div className="stats">
          <span>字数 <b>{m.words}</b></span><span>图片 <b>{m.images}</b></span>
          <span>表格 <b>{m.tables}</b></span><span>大小 <b>{(m.size_kb / 1024).toFixed(1)}MB</b></span>
        </div>
        {m.summary && m.summary !== '(待提炼)' && <p className="muted">概要：{m.summary}</p>}
      </div>

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>✎ 提交新版本（更新此模块）</h3>
        <form onSubmit={submit}>
          <div className="filters" style={{ marginBottom: 0 }}>
            <label style={{ margin: 0 }}>版本号 <input style={{ width: 120 }} placeholder="v2" value={form.version} onChange={e => setForm({ ...form, version: e.target.value })} /></label>
            <label style={{ margin: 0 }}>维护人 <input style={{ width: 140 }} placeholder="自动沿用当前" value={form.keeper} onChange={e => setForm({ ...form, keeper: e.target.value })} /></label>
            <label style={{ margin: 0 }}>文件 <input style={{ width: 220 }} placeholder="模块文件.docx" value={form.file} onChange={e => setForm({ ...form, file: e.target.value })} /></label>
            <button className="btn" type="submit">提交</button>
          </div>
          <label>更新日志</label>
          <textarea rows={2} value={form.log} onChange={e => setForm({ ...form, log: e.target.value })} />
          {msg && <p style={{ color: '#16a34a', fontSize: 13 }}>{msg}</p>}
        </form>
      </div>

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>版本历史（{d.versions.length}）</h3>
        {d.versions.map((v, i) => (
          <div key={v.id} className="version-item">
            <span className="seq">{i + 1}.</span> <b>{v.version}</b> · {v.updated_at} · {v.keeper || '—'}
            {v.file && <span className="muted"> · {v.file}</span>}
            {v.log && <div className="muted" style={{ marginTop: 4 }}>{v.log}</div>}
          </div>
        ))}
      </div>

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>更新日志（{d.logs.length}）</h3>
        {d.logs.map((l, i) => <div key={l.id} className="log-item"><span className="seq">{i + 1}.</span> <span className="muted">{l.created_at}</span> {l.detail}</div>)}
      </div>
    </div>
  )
}
