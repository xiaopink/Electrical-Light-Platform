import { useEffect, useRef, useState } from 'react'

const API = '/api'
const STATE_LABEL = { queued: '排队中', running: '运行中', done: '已完成', error: '失败', cancelled: '已取消' }

export default function FillView() {
  const [dir, setDir] = useState('')
  const [tpls, setTpls] = useState({ dir: '', exists: false, items: [] })
  const [selected, setSelected] = useState([])
  const [moduleDir, setModuleDir] = useState('模块库_demo')
  const [tag, setTag] = useState('')
  const [msg, setMsg] = useState('')
  const [job, setJob] = useState(null)
  const [history, setHistory] = useState([])
  const [locked, setLocked] = useState(false)
  const [scanMsg, setScanMsg] = useState('')
  const timer = useRef(null)
  const lastRunning = useRef(null)

  const fetchHistory = () => fetch(`${API}/fill/history`).then(r => r.json()).catch(() => [])

  const stopPolling = () => { clearInterval(timer.current); timer.current = null }

  const startPolling = () => {
    stopPolling()
    timer.current = setInterval(async () => {
      try {
        const list = await fetchHistory()
        setHistory(list)
        const running = list.find(h => h.state === 'running')
        const queued = list.filter(h => h.state === 'queued').sort((a, b) => (a.queue_pos ?? 999) - (b.queue_pos ?? 999))
        if (running) {
          lastRunning.current = running.id
          setJob(running)
        } else if (queued.length) {
          setJob(queued[0])
        } else {
          stopPolling()
          setJob(prev => {
            const finished = lastRunning.current ? list.find(h => h.id === lastRunning.current) : null
            if (finished) return finished
            return prev ? (list.find(h => h.id === prev.id) || prev) : prev
          })
        }
      } catch { /* 网络抖动时继续轮询 */ }
    }, 800)
  }

  useEffect(() => {
    fetchHistory().then(list => {
      setHistory(list || [])
      if ((list || []).some(h => h.state === 'running' || h.state === 'queued')) {
        const running = list.find(h => h.state === 'running')
        if (running) { lastRunning.current = running.id; setJob(running) }
        startPolling()
      }
    })
    return () => stopPolling()
  }, [])

  const scan = async d => {
    const params = new URLSearchParams()
    if (d) params.set('dir', d)
    setScanMsg('扫描中…')
    const r = await fetch(`${API}/templates${params.toString() ? '?' + params : ''}`)
    const j = await r.json()
    setTpls(j)
    if (j.exists === false) { setScanMsg(`目录不存在：${j.dir}`); setSelected([]) }
    else if (!j.items || !j.items.length) { setScanMsg(`该目录下没有 .docx 模板：${j.dir}`); setSelected([]) }
    else { setScanMsg(`找到 ${j.items.length} 个模板`); setSelected(j.items.map(f => `${j.dir}/${f}`)) }
    if (j.dir) setDir(j.dir)
    localStorage.setItem('tpl_dir', j.dir)
  }

  const toggle = full => setSelected(prev => prev.includes(full) ? prev.filter(x => x !== full) : [...prev, full])

  const start = async () => {
    if (!selected.length) { setMsg('请先扫描并选择模板'); return }
    if (selected.length === 1 && !tag.trim()) { setMsg('请填写包名（tag）'); return }
    setMsg('')
    try {
      const single = selected.length === 1
      const url = single ? `${API}/fill` : `${API}/fill/batch`
      const body = single
        ? { template: selected[0], module_dir: moduleDir, out_dir: 'outputs', tag: tag.trim() }
        : { templates: selected, module_dir: moduleDir, out_dir: 'outputs' }
      const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      const j = await r.json()
      if (!r.ok) { setMsg('启动失败：' + (j.detail || JSON.stringify(j))); return }
      const first = j.id ? j : (j.jobs && j.jobs[0])
      if (first) setJob(first)
      setHistory(await fetchHistory())
      startPolling()
    } catch (e) {
      setMsg('启动失败：' + e.message)
    }
  }

  const cancelJob = async id => {
    try {
      const r = await fetch(`${API}/fill/${id}/cancel`, { method: 'POST' })
      if (!r.ok) {
        const e = await r.json().catch(() => ({}))
        setMsg('取消失败：' + (e.detail || r.status))
        return
      }
      const list = await fetchHistory()
      setHistory(list)
      setJob(prev => (prev && prev.id === id ? (list.find(h => h.id === id) || prev) : prev))
    } catch (e) { setMsg('取消失败：' + e.message) }
  }

  const runningJob = history.find(h => h.state === 'running')
  const queuedJobs = history.filter(h => h.state === 'queued').sort((a, b) => (a.queue_pos ?? 999) - (b.queue_pos ?? 999))

  return (
    <div>
      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>一键成稿（自动生成投标技术文件）</h3>
        <div className="filters">
          <input
            placeholder="模板所在目录（.docx）" value={dir} disabled={locked}
            onChange={e => setDir(e.target.value)} style={{ width: 420 }} />
          <button className="btn" onClick={() => scan(dir)}>扫描模板</button>
          <button className="btn ghost" onClick={() => setLocked(!locked)}>{locked ? '修改目录' : '锁定'}</button>
          {scanMsg && <span style={{ color: scanMsg.startsWith('找到') ? '#16a34a' : '#b45309', fontSize: 13 }}>{scanMsg}</span>}
        </div>
        {tpls.items?.length > 0 && (
          <div className="tpl-list">
            <div className="tpl-tools">
              <span className="muted">已选 {selected.length} / {tpls.items.length}</span>
              <button className="icon-btn" onClick={() => setSelected(tpls.items.map(f => `${tpls.dir}/${f}`))}>全选</button>
              <button className="icon-btn" onClick={() => setSelected([])}>全不选</button>
            </div>
            {tpls.items.map(f => {
              const full = `${tpls.dir}/${f}`
              return (
                <label key={f} className="tpl-item">
                  <input type="checkbox" checked={selected.includes(full)} onChange={() => toggle(full)} />
                  <span>{f}</span>
                </label>
              )
            })}
          </div>
        )}
        <div className="filters" style={{ marginTop: 8 }}>
          <label style={{ margin: 0 }}>包名(tag) <input style={{ width: 120 }} placeholder="包3" value={tag} onChange={e => setTag(e.target.value)} /></label>
          <label style={{ margin: 0 }}>模块库 <input style={{ width: 200 }} placeholder="模块库_demo" value={moduleDir} onChange={e => setModuleDir(e.target.value)} /></label>
          <button className="btn primary" onClick={start}>{selected.length > 1 ? `批量生成（${selected.length}）` : '开始生成'}</button>
          {msg && <span style={{ color: '#b91c1c', fontSize: 13 }}>{msg}</span>}
          {selected.length > 1 && <span className="muted" style={{ fontSize: 12 }}>多选时按文件名自动生成包名，按顺序串行执行</span>}
        </div>
      </div>

      {job && (
        <div className="card glass-top">
          <h3 style={{ marginTop: 0 }}>
            {job.state === 'running' ? `当前任务（${job.tag}）`
              : job.state === 'done' ? `已完成（${job.tag}）`
              : job.state === 'queued' ? `排队中（${job.tag}）`
              : job.state === 'cancelled' ? `已取消（${job.tag}）`
              : `失败（${job.tag}）`}
          </h3>
          <div className="stats">
            <span>模板 <b>{job.template}</b></span>
            <span>状态 <b>{STATE_LABEL[job.state] || job.state}</b></span>
            {job.out_docx && <span>成稿 <b>{job.out_docx}</b></span>}
          </div>
          {(job.state === 'running' || job.state === 'done') && (
            <div className="progress-box">
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${Math.min(100, Math.max(0, job.progress?.pct ?? (job.state === 'done' ? 100 : 0)))}%` }} />
              </div>
              <div className="progress-line">
                <b>{Math.round(job.progress?.pct ?? (job.state === 'done' ? 100 : 0))}%</b>
                <span>{job.progress?.stage || (job.state === 'done' ? '完成' : '准备中…')}</span>
                {job.progress?.detail && <span className="muted">{job.progress.detail}</span>}
              </div>
            </div>
          )}
          {job.logs?.length > 0 && (
            <div className="progress-logs">
              {job.logs.slice(-8).map((line, i) => <div key={i} className="muted">{line}</div>)}
            </div>
          )}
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

      {queuedJobs.length > 0 && (
        <div className="card glass-top">
          <h3 style={{ marginTop: 0 }}>等待队列（{queuedJobs.length}{runningJob ? ' · 当前有 1 个在运行' : ''}）</h3>
          <p className="muted" style={{ marginTop: 0 }}>按顺序串行处理，排队中的任务可手动取消。</p>
          {queuedJobs.map((q, i) => (
            <div key={q.id} className="queue-item">
              <span className="queue-pos">第 {q.queue_pos ?? i + 1} 位</span>
              <div className="queue-info">
                <b>{q.tag || q.id}</b>
                <span className="muted">{String(q.template || '').split('/').pop()}</span>
              </div>
              <button className="icon-btn" onClick={() => cancelJob(q.id)}>取消</button>
            </div>
          ))}
        </div>
      )}

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>历史任务（{history.length}）</h3>
        {history.length === 0 && <p className="muted">暂无任务。</p>}
        {history.map((h, i) => (
          <div key={h.id} className="version-item">
            <span className="seq">{i + 1}.</span> <b>{h.tag || h.id}</b> · {STATE_LABEL[h.state] || h.state} · {h.created}
            {h.state === 'queued' && h.queue_pos ? <span className="muted"> · 第 {h.queue_pos} 位</span> : null}
            {h.state === 'running' && h.progress ? <span className="muted"> · {Math.round(h.progress.pct || 0)}% {h.progress.stage || ''}</span> : null}
            {h.out_docx && <span className="muted"> · {h.out_docx}</span>}
            {h.state === 'queued' && <button className="icon-btn" onClick={() => cancelJob(h.id)}>取消</button>}
            {h.state === 'error' && h.error && <div className="muted" style={{ color: '#b91c1c' }}>{String(h.error).slice(0, 200)}</div>}
          </div>
        ))}
      </div>
    </div>
  )
}
