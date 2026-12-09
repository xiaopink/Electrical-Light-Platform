import { useEffect, useRef, useState } from 'react'

const API = '/api'

export default function FillView() {
  const [dir, setDir] = useState('')
  const [tpls, setTpls] = useState({ dir: '', exists: false, items: [] })
  const [tpl, setTpl] = useState('')
  const [moduleDir, setModuleDir] = useState('模块库_demo')
  const [tag, setTag] = useState('')
  const [msg, setMsg] = useState('')
  const [job, setJob] = useState(null)
  const [history, setHistory] = useState([])
  const [locked, setLocked] = useState(() => !localStorage.getItem('tpl_dir'))
  const timer = useRef(null)

  useEffect(() => { refreshHistory() }, [])
  useEffect(() => () => clearInterval(timer.current), [])

  const refreshHistory = () => fetch(`${API}/fill/history`).then(r => r.json()).then(setHistory).catch(() => {})

  const scan = async d => {
    const params = new URLSearchParams()
    if (d) params.set('dir', d)
    const r = await fetch(`${API}/templates${params.toString() ? '?' + params : ''}`)
    const j = await r.json()
    setTpls(j)
    if (j.items && j.items.length) setTpl(`${j.dir}/${j.items[0]}`)
    localStorage.setItem('tpl_dir', j.dir)
  }

  const start = async () => {
    if (!tpl || !tag.trim()) { setMsg('请选择模板并填写包名（tag）'); return }
    setMsg('')
    const r = await fetch(`${API}/fill`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ template: tpl, module_dir: moduleDir, out_dir: 'outputs', tag: tag.trim() }),
    })
    const j = await r.json()
    if (j.error && !j.id) { setMsg('启动失败：' + JSON.stringify(j)); return }
    setJob(j); setLocked(true)
    clearInterval(timer.current)
    timer.current = setInterval(async () => {
      const jr = await fetch(`${API}/fill/${j.id}`).then(x => x.json())
      if (jr.state !== 'running') { setJob(jr); clearInterval(timer.current); refreshHistory() } else setJob(jr)
    }, 2000)
  }

  return (
    <div>
      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>一键成稿（自动生成投标技术文件）</h3>
        <div className="filters">
          <input
            placeholder="模板所在目录（.docx）" value={dir} disabled={locked}
            onChange={e => setDir(e.target.value)} style={{ width: 420 }} />
          <button className="btn" disabled={locked} onClick={() => scan(dir)}>扫描模板</button>
          <button className="btn ghost" onClick={() => setLocked(!locked)}>{locked ? '修改目录' : '锁定'}</button>
        </div>
        {tpls.items?.length > 0 && (
          <div className="tpl-list">
            {tpls.items.map(f => (
              <label key={f} className="tpl-item">
                <input type="radio" name="tpl" checked={tpl === `${tpls.dir}/${f}`} onChange={() => setTpl(`${tpls.dir}/${f}`)} />
                <span>{f}</span>
              </label>
            ))}
          </div>
        )}
        <div className="filters" style={{ marginTop: 8 }}>
          <label style={{ margin: 0 }}>包名(tag) <input style={{ width: 120 }} placeholder="包3" value={tag} onChange={e => setTag(e.target.value)} /></label>
          <label style={{ margin: 0 }}>模块库 <input style={{ width: 200 }} placeholder="模块库_demo" value={moduleDir} onChange={e => setModuleDir(e.target.value)} /></label>
          <button className="btn primary" onClick={start} disabled={locked && !tpl}>开始生成</button>
          {msg && <span style={{ color: '#b91c1c', fontSize: 13 }}>{msg}</span>}
        </div>
      </div>

      {job && (
        <div className="card glass-top">
          <h3 style={{ marginTop: 0 }}>
            任务 {job.state === 'running' ? `生成中…（${job.tag}）` : job.state === 'done' ? `已完成（${job.tag}）` : '失败'}
          </h3>
          <div className="stats">
            <span>模板 <b>{job.template}</b></span>
            <span>状态 <b>{job.state}</b></span>
            {job.out_docx && <span>成稿 <b>{job.out_docx}</b></span>}
          </div>
          {job.state === 'error' && <pre className="errbox">{job.error}</pre>}
          {job.state === 'done' && job.result && (
            <div>
              <p style={{ color: job.result['通过'] ? '#16a34a' : '#b45309', fontWeight: 600 }}>
                {job.result['通过'] ? '✅ 通过（人工终审）' : '⚠️ 有需关注项'}
              </p>
              <div className="stats">
                <span>段落 <b>{job.result.summary['成稿段落']}</b></span>
                <span>表格 <b>{job.result.summary['成稿表格']}</b></span>
                <span>图片 <b>{job.result.summary['成稿图片']}</b></span>
                <span>空白叶 <b>{job.result.summary['成稿空白叶']}</b></span>
              </div>
              {job.result['未填充空白']?.length > 0 && (
                <div className="muted">{job.result['未填充空白'].length} 处待确认：{job.result['未填充空白'].join('；')}</div>
              )}
              {job.result['批注清单']?.length > 0 && (
                <div className="muted">{job.result['批注清单'].length} 条自动改动（已加批注）：{job.result['批注清单'].map(o => `[${o.章节}] ${o.动作}`).join('；')}</div>
              )}
              {job.result['保留事项']?.length > 0 && (
                <div className="muted">{job.result['保留事项'].length} 条保留事项：{job.result['保留事项'].join('；')}</div>
              )}
            </div>
          )}
        </div>
      )}

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>历史任务（{history.length}）</h3>
        {history.length === 0 && <p className="muted">暂无任务。</p>}
        {history.map((h, i) => (
          <div key={h.id} className="version-item">
            <span className="seq">{i + 1}.</span> <b>{h.tag || h.id}</b> · {h.state} · {h.created}
            {h.out_docx && <span className="muted"> · {h.out_docx}</span>}
            {h.state === 'error' && h.error && <div className="muted" style={{ color: '#b91c1c' }}>{String(h.error).slice(0, 200)}</div>}
          </div>
        ))}
      </div>
    </div>
  )
}
