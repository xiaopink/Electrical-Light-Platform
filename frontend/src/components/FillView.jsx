import { useEffect, useRef, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'
import { defaultModuleNames, groupModules, synchronizeModuleSelection } from '../moduleSync'

const API = '/api'
const STATE_LABEL = { queued: '排队中', running: '运行中', done: '已完成', error: '失败', cancelled: '已取消' }
const MODE_LABEL = { tree_sync: '仅填空章', block_sync: '补充同层块', preserve: '保留模板' }
const WEEKDAYS = ['一', '二', '三', '四', '五', '六', '日']

const pad2 = n => String(n).padStart(2, '0')
const dateKey = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`
const fileName = p => String(p || '').split(/[\\/]/).pop()
const splitAction = text => {
  const value = String(text || '')
  const idx = value.indexOf('：')
  return idx > 0 && idx <= 8 ? [value.slice(0, idx), value.slice(idx + 1)] : ['自动改动', value]
}

export default function FillView({ source = '', currentUser }) {
  const isAdmin = currentUser?.role === 'admin'
  const canManageJob = item => isAdmin || (item?.created_by_id != null && item.created_by_id === currentUser?.id)
  const [dir, setDir] = useState(() => localStorage.getItem('tpl_dir') || '')
  const [tpls, setTpls] = useState({ dir: '', exists: false, items: [] })
  const [selected, setSelected] = useState([])
  const [modules, setModules] = useState([])
  const [selectedModules, setSelectedModules] = useState([])
  const [msg, setMsg] = useState('')
  const [job, setJob] = useState(null)
  const [history, setHistory] = useState([])
  const [locked, setLocked] = useState(false)
  const [scanMsg, setScanMsg] = useState('')
  const [jobMsg, setJobMsg] = useState('')
  const [preview, setPreview] = useState(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [viewMonth, setViewMonth] = useState(() => {
    const d = new Date()
    return new Date(d.getFullYear(), d.getMonth(), 1)
  })
  const [selectedDate, setSelectedDate] = useState(() => dateKey(new Date()))
  const [todayKey, setTodayKey] = useState(() => dateKey(new Date()))
  const timer = useRef(null)
  const lastRunning = useRef(null)
  const modulesRef = useRef([])
  const selectedModulesRef = useRef([])
  const previewSeq = useRef(0)
  const previewKey = useRef('')

  const fetchHistory = () => apiFetch(`${API}/fill/history`, { cache: 'no-store' }).then(r => (r.ok ? r.json() : [])).catch(() => [])
  const downloadUrl = (id, kind) => `${API}/fill/${id}/download?kind=${kind}`

  const revealJob = async id => {
    setJobMsg('')
    try {
      const r = await apiFetch(`${API}/fill/${id}/reveal`, { method: 'POST' })
      if (!r.ok) {
        const e = await r.json().catch(() => ({}))
        setJobMsg('打开文件夹失败：' + extractErrorMessage(e, String(r.status)))
      }
    } catch (e) {
      setJobMsg('打开文件夹失败：' + e.message)
    }
  }

  const runPreview = async () => {
    if (!selected.length) { setMsg('请先扫描并选择模板'); return }
    if (!selectedModules.length) { setMsg('请至少勾选一个填充模块'); return }
    const seq = ++previewSeq.current
    setPreviewBusy(true); setMsg('')
    try {
      const r = await apiFetch(`${API}/fill/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ templates: selected, modules: selectedModules, source }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, String(r.status)))
      if (previewSeq.current === seq) setPreview(data)
    } catch (e) {
      if (previewSeq.current === seq) setMsg('匹配预览失败：' + e.message)
    } finally {
      setPreviewBusy(false)
    }
  }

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

  useEffect(() => {
    let cancelled = false
    let inFlight = false
    const loadModules = () => {
      if (inFlight) return
      inFlight = true
      apiFetch(`${API}/modules?source=${encodeURIComponent(source)}`, { cache: 'no-store' })
        .then(r => {
          if (!r.ok) throw new Error(String(r.status))
          return r.json()
        })
        .then(d => {
          if (cancelled) return
          const synced = synchronizeModuleSelection(modulesRef.current, selectedModulesRef.current, d.items || [])
          modulesRef.current = synced.items
          selectedModulesRef.current = synced.selected
          setModules(synced.items)
          setSelectedModules(synced.selected)
        })
        .catch(() => { /* 保留上次成功同步的模块清单 */ })
        .finally(() => { inFlight = false })
    }
    const onFocus = () => loadModules()
    const onVisibility = () => { if (document.visibilityState === 'visible') loadModules() }
    loadModules()
    const moduleTimer = setInterval(loadModules, 5000)
    window.addEventListener('focus', onFocus)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      cancelled = true
      clearInterval(moduleTimer)
      window.removeEventListener('focus', onFocus)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [source])

  // 来源、已选模板或已选模块变化时，使旧预演结果失效并清空，避免展示过期内容
  useEffect(() => {
    const key = `${source}\u0001${[...(selected || [])].sort().join('\u0001')}\u0001${[...(selectedModules || [])].sort().join('\u0001')}`
    if (previewKey.current && previewKey.current !== key) {
      previewSeq.current += 1
      setPreview(null)
    }
    previewKey.current = key
  }, [source, selected, selectedModules])

  const scan = async d => {
    const params = new URLSearchParams()
    if (d) params.set('dir', d)
    setScanMsg('扫描中…')
    const r = await apiFetch(`${API}/templates${params.toString() ? '?' + params : ''}`)
    const j = await r.json()
    setTpls(j)
    if (j.exists === false) { setScanMsg(`目录不存在：${j.dir}`); setSelected([]) }
    else if (!j.items || !j.items.length) { setScanMsg(`该目录下没有 .docx 模板：${j.dir}`); setSelected([]) }
    else { setScanMsg(`找到 ${j.items.length} 个模板`); setSelected(j.items.map(f => `${j.dir}/${f}`)) }
    if (j.dir) setDir(j.dir)
    localStorage.setItem('tpl_dir', j.dir)
  }

  const toggle = (value, setter) => setter(prev => prev.includes(value) ? prev.filter(x => x !== value) : [...prev, value])
  const updateModuleSelection = updater => {
    const previous = selectedModulesRef.current
    const next = typeof updater === 'function' ? updater(previous) : updater
    selectedModulesRef.current = next
    setSelectedModules(next)
  }

  const start = async () => {
    if (!selected.length) { setMsg('请先扫描并选择模板'); return }
    if (!selectedModules.length) { setMsg('请至少勾选一个填充模块'); return }
    setMsg(''); setJobMsg('')
    try {
      const r = await apiFetch(`${API}/fill/batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ templates: selected, modules: selectedModules, out_dir: 'outputs', source }),
      })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) { setMsg('启动失败：' + extractErrorMessage(j, String(r.status))); return }
      const first = j.jobs && j.jobs[0]
      if (first) setJob(first)
      setHistory(await fetchHistory())
      startPolling()
    } catch (e) {
      setMsg('启动失败：' + e.message)
    }
  }

  const cancelJob = async id => {
    try {
      const r = await apiFetch(`${API}/fill/${id}/cancel`, { method: 'POST' })
      if (!r.ok) {
        const e = await r.json().catch(() => ({}))
        setMsg('取消失败：' + extractErrorMessage(e, String(r.status)))
        return
      }
      const list = await fetchHistory()
      setHistory(list)
      setJob(prev => (prev && prev.id === id ? (list.find(h => h.id === id) || prev) : prev))
    } catch (e) { setMsg('取消失败：' + e.message) }
  }

  const deleteJob = async id => {
    const target = history.find(h => h.id === id)
    if (!window.confirm(`确定删除“${target?.tag || id}”的历史记录吗？\n只删除任务信息，不删除已生成的成稿和检查报告。`)) return
    try {
      const r = await apiFetch(`${API}/fill/${id}`, { method: 'DELETE' })
      if (!r.ok) {
        const e = await r.json().catch(() => ({}))
        setMsg('删除失败：' + extractErrorMessage(e, String(r.status)))
        return
      }
      const list = await fetchHistory()
      setHistory(list)
      setJob(prev => (prev && prev.id === id ? null : prev))
    } catch (e) { setMsg('删除失败：' + e.message) }
  }

  const goMonth = delta => {
    const target = new Date(viewMonth.getFullYear(), viewMonth.getMonth() + delta, 1)
    const today = new Date()
    setViewMonth(target)
    setSelectedDate(target.getFullYear() === today.getFullYear() && target.getMonth() === today.getMonth()
      ? dateKey(today)
      : dateKey(target))
  }

  const goToday = () => {
    const today = new Date()
    setViewMonth(new Date(today.getFullYear(), today.getMonth(), 1))
    setSelectedDate(dateKey(today))
    setTodayKey(dateKey(today))
  }

  const runningJob = history.find(h => h.state === 'running')
  const queuedJobs = history.filter(h => h.state === 'queued').sort((a, b) => (a.queue_pos ?? 999) - (b.queue_pos ?? 999))
  const monthYear = viewMonth.getFullYear()
  const monthIndex = viewMonth.getMonth()
  const leading = (new Date(monthYear, monthIndex, 1).getDay() + 6) % 7
  const monthDays = new Date(monthYear, monthIndex + 1, 0).getDate()
  const trailing = (7 - (leading + monthDays) % 7) % 7
  const dayCells = [
    ...Array.from({ length: leading }, () => null),
    ...Array.from({ length: monthDays }, (_, i) => i + 1),
    ...Array.from({ length: trailing }, () => null),
  ]
  const dayCounts = history.reduce((acc, h) => {
    const key = String(h.created || '').slice(0, 10)
    if (key) acc[key] = (acc[key] || 0) + 1
    return acc
  }, {})
  const selectedTasks = history.filter(h => String(h.created || '').slice(0, 10) === selectedDate)
  const selectedParts = selectedDate.split('-').map(Number)
  const selectedWeekday = WEEKDAYS[(new Date(selectedParts[0], selectedParts[1] - 1, selectedParts[2]).getDay() + 6) % 7]
  const progressPct = job
    ? (job.state === 'error' ? 100 : Math.min(100, Math.max(0, job.progress?.pct ?? (job.state === 'done' ? 100 : 0))))
    : 0
  const progressHue = Math.round(215 - progressPct * 0.8)
  const progressColor = job?.state === 'error' ? '#dc2626' : `hsl(${progressHue} 78% 42%)`
  const progressFill = job?.state === 'error'
    ? 'linear-gradient(90deg, #ef4444, #dc2626)'
    : `linear-gradient(90deg, hsl(${progressHue - 14} 82% 50%), hsl(${progressHue} 78% 43%))`
  const moduleGroups = groupModules(modules).map((group, index) => {
    const names = group.items.map(item => item.name)
    const bases = names.map(name => name.replace(/[（(][^（）()]*[）)]\s*$/, ''))
    const isVariantGroup = group.items.length > 1 || group.key !== names[0]
    const commonBase = isVariantGroup && bases.every(base => base === bases[0]) ? bases[0] : ''
    return {
      ...group,
      index,
      label: commonBase || group.key,
      variants: group.items.map((item, i) => ({
        ...item,
        label: commonBase ? names[i].slice(commonBase.length).replace(/^[（(]|[）)]$/g, '') || names[i] : names[i],
      })),
    }
  })
  const enabledGroupCount = moduleGroups.filter(group => group.items.some(item => selectedModules.includes(item.name))).length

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
              <b className="picker-title">待生成模板</b>
              <span className="muted">已选 {selected.length} / {tpls.items.length}</span>
              <button className="icon-btn" onClick={() => setSelected(tpls.items.map(f => `${tpls.dir}/${f}`))}>全选</button>
              <button className="icon-btn" onClick={() => setSelected([])}>全不选</button>
            </div>
            {tpls.items.map(f => {
              const full = `${tpls.dir}/${f}`
              return (
                <label key={f} className="tpl-item">
                  <input type="checkbox" checked={selected.includes(full)} onChange={() => toggle(full, setSelected)} />
                  <span>{f}</span>
                </label>
              )
            })}
          </div>
        )}

        <div className="module-picker">
          <div className="tpl-tools">
            <b className="picker-title">填充模块</b>
            <span className="muted">已启用 {enabledGroupCount} / {moduleGroups.length} 个章节 · 已选 {selectedModules.length} 个模块</span>
            <button className="icon-btn" onClick={() => updateModuleSelection(defaultModuleNames(modules))}>全选</button>
            <button className="icon-btn" onClick={() => updateModuleSelection([])}>全不选</button>
          </div>
          {modules.length === 0
            ? <span className="muted">{source === 'cloud' ? '网盘模块库未连接或为空——请连上网盘后切换使用' : '暂无可用模块'}</span>
            : (
              <div className="module-grid">
                {moduleGroups.map(group => {
                  const selected = group.items.find(item => selectedModules.includes(item.name))
                  const enabled = Boolean(selected)
                  const groupNames = new Set(group.items.map(item => item.name))
                  const apply = nextSet => updateModuleSelection(modules
                    .filter(item => nextSet.has(item.name))
                    .map(item => item.name))
                  return (
                    <div key={group.key} className={`module-group${enabled ? ' enabled' : ''}`}>
                      <label className="module-group-main" title={group.label}>
                        <input
                          type="checkbox" checked={enabled}
                          onChange={e => {
                            const next = new Set(selectedModules.filter(name => !groupNames.has(name)))
                            if (e.target.checked) next.add(group.items[0].name)
                            apply(next)
                          }} />
                        <span className="module-group-title">{group.label}</span>
                        {group.items.length > 1 && <span className="module-variant-count">{group.items.length} 选 1</span>}
                      </label>
                      {group.items.length > 1 && (
                        <div className="variant-list">
                          {group.variants.map(item => {
                            const checked = selectedModules.includes(item.name)
                            return (
                              <label key={item.name} className={`variant-option${checked ? ' on' : ''}`} title={item.name}>
                                <input
                                  type="radio" name={`module-group-${group.index}`} checked={checked}
                                  onChange={() => {
                                    const next = new Set(selectedModules.filter(name => !groupNames.has(name)))
                                    next.add(item.name)
                                    apply(next)
                                  }} />
                                <span>{item.label}</span>
                              </label>
                            )
                          })}
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
        </div>

        <div className="filters" style={{ marginTop: 12, marginBottom: 0 }}>
          <button className="btn primary" onClick={start} disabled={!selected.length || !selectedModules.length}>
            {selected.length > 1 ? `批量生成（${selected.length}）` : '生成成稿'}
          </button>
          <button className="btn ghost" type="button" onClick={runPreview} disabled={!selected.length || !selectedModules.length || previewBusy}>
            {previewBusy ? '预演中…' : '匹配预览'}
          </button>
          {msg && <span style={{ color: '#b91c1c', fontSize: 13 }}>{msg}</span>}
          <span className="muted" style={{ fontSize: 12 }}>
            各章节可独立勾选；同章节有多个版本时单选一个。包名自动取文件名中的包号，任务按顺序串行执行
          </span>
        </div>
      </div>

      {preview && (
        <div className="card glass-top preview-card">
          <div className="preview-head">
            <div>
              <h3>匹配预览（只读预演，不写成稿）</h3>
              <p className="muted">按当前模板和勾选模块预演章节命中情况，提前发现标题不一致或未匹配空白。</p>
            </div>
            <button className="icon-btn" type="button" onClick={() => setPreview(null)}>收起</button>
          </div>
          {preview.items?.map((item, idx) => (
            <details key={item.template} className="preview-template" open={idx === 0}>
              <summary>
                <b>{fileName(item.template)}</b>
                <span>空白 {item.blank_count}</span>
                <span className="ok-text">命中 {item.matched_count}</span>
                <span className={item.unmatched_count ? 'warn-text' : ''}>未匹配 {item.unmatched_count}</span>
              </summary>
              <div className="preview-chapters">
                {item.chapters?.map(ch => (
                  <div key={ch.chapter} className={`preview-chapter${ch.unmatched_count ? ' warn' : ch.matched_count ? ' ok' : ''}`}>
                    <div className="preview-chapter-head">
                      <b>{ch.chapter}</b>
                      <span className={`mode-chip mode-${ch.mode}`}>{MODE_LABEL[ch.mode] || ch.mode}</span>
                      {ch.annotations?.map(a => <span key={a} className="preview-anno">{a}</span>)}
                      <span className="preview-count">
                        {ch.blank_count === 0 ? (ch.mode === 'preserve' ? '按策略保留模板' : (ch.module ? '章节标题已命中' : '模板已有内容')) : `命中 ${ch.matched_count} / 未匹配 ${ch.unmatched_count}`}
                      </span>
                    </div>
                    {(ch.module || ch.matched?.length > 0) && (
                      <div className="preview-modules">
                        {ch.module && <span className="preview-module chapter-module">章节模块：{ch.module}</span>}
                        {[...new Set(ch.matched.map(x => x.module))].map(name => <span key={name} className="preview-module">{name}</span>)}
                      </div>
                    )}
                    {ch.unmatched?.length > 0 && <div className="preview-unmatched">未匹配空白：{ch.unmatched.join('；')}</div>}
                  </div>
                ))}
              </div>
              {Array.isArray(item.unmatched_blank) && item.unmatched_blank.length > 0 && (
                <div className="preview-unmatched template-unmatched">
                  <b>未命中章节模块的空白（{item.unmatched_blank.length}）：</b>
                  <ul className="preview-blank-list">
                    {item.unmatched_blank.map(p => <li key={p}>{p}</li>)}
                  </ul>
                </div>
              )}
            </details>
          ))}
        </div>
      )}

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
            <span>模板 <b>{fileName(job.template)}</b></span>
            <span>状态 <b>{STATE_LABEL[job.state] || job.state}</b></span>
            {job.created_by_name && <span>发起人 <b>{job.created_by_name}</b></span>}
            {Array.isArray(job.modules) && <span>模块 <b>{job.modules.length} 个</b></span>}
            {job.out_docx && <span>成稿 <b>{fileName(job.out_docx)}</b></span>}
          </div>
          {Array.isArray(job.modules) && job.modules.length > 0 && (
            <div className="selected-module-note" title={job.modules.join('、')}>本次使用：{job.modules.join('、')}</div>
          )}
          {job.state === 'done' && (
            <div className="job-actions">
              <a className="btn ghost btn-link" href={downloadUrl(job.id, 'docx')}>↓ 下载成稿</a>
              <a className="btn ghost btn-link" href={downloadUrl(job.id, 'report')}>↓ 下载检查报告</a>
              <button className="btn secondary" type="button" onClick={() => revealJob(job.id)}>在 Finder 中显示</button>
              {jobMsg && <span className="form-error inline">{jobMsg}</span>}
            </div>
          )}
          {['running', 'done', 'error'].includes(job.state) && (
            <div className="progress-box">
              <div className={`progress-track${job.state === 'error' ? ' progress-error' : ''}`}>
                <div className="progress-fill" style={{ width: `${progressPct}%`, background: progressFill }} />
              </div>
              <div className="progress-line">
                <b style={{ color: progressColor }}>{Math.round(progressPct)}%</b>
                <span style={{ color: job.state === 'error' ? '#b91c1c' : undefined }}>
                  {job.state === 'error' ? '执行失败' : (job.progress?.stage || (job.state === 'done' ? '完成' : '准备中…'))}
                </span>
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
            <div className="result-panel">
              <div className={`result-banner ${job.result['通过'] ? 'ok' : 'warn'}`}>
                <b>{job.result['通过'] ? '✓ 检查通过' : '! 有需关注项'}</b>
                <span>{job.result['通过'] ? '自动检查已完成，仍请人工终审' : '请先核对下方提示，再进入人工终审'}</span>
              </div>
              <div className="stats">
                <span>段落 <b>{job.result.summary['成稿段落']}</b></span>
                <span>表格 <b>{job.result.summary['成稿表格']}</b></span>
                <span>图片 <b>{job.result.summary['成稿图片']}</b></span>
                <span>空白叶 <b>{job.result.summary['成稿空白叶']}</b></span>
              </div>
              {job.result['未填充空白']?.length > 0 && (
                <div className="result-section attention">
                  <div className="result-section-head">
                    <b>未填充空白</b>
                    <span>{job.result['未填充空白'].length} 处待确认</span>
                  </div>
                  <div className="result-tag-list">
                    {job.result['未填充空白'].map((item, i) => <span key={i} className="result-tag">{item}</span>)}
                  </div>
                </div>
              )}
              {job.result['批注清单']?.length > 0 && (
                <div className="result-section">
                  <div className="result-section-head">
                    <b>自动改动</b>
                    <span>{job.result['批注清单'].length} 条 · 均已在成稿中加批注</span>
                  </div>
                  <div className="change-list">
                    {job.result['批注清单'].map((item, i) => {
                      const [kind, detail] = splitAction(item.动作)
                      return (
                        <div key={i} className="change-item">
                          <span className="change-number">{i + 1}</span>
                          <div className="change-body">
                            <div className="change-head">
                              <span className="change-kind">{kind}</span>
                              <b>{item.章节}</b>
                            </div>
                            <div className="change-detail">{detail}</div>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}
              {job.result['保留事项']?.length > 0 && (
                <div className="result-section">
                  <div className="result-section-head">
                    <b>保留事项</b>
                    <span>{job.result['保留事项'].length} 条 · 请人工决定</span>
                  </div>
                  <div className="result-tag-list">
                    {job.result['保留事项'].map((item, i) => <span key={i} className="result-tag">{item}</span>)}
                  </div>
                </div>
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
                <span className="muted">{fileName(q.template)}{q.created_by_name ? ` · ${q.created_by_name}` : ''}</span>
              </div>
              {canManageJob(q) && <button className="icon-btn" onClick={() => cancelJob(q.id)}>取消</button>}
            </div>
          ))}
        </div>
      )}

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>历史任务（{history.length}）</h3>
        <div className="history-layout">
          <section className="calendar-panel">
            <div className="calendar-head">
              <button className="calendar-nav" onClick={() => goMonth(-1)} aria-label="上个月">‹</button>
              <b>{monthYear}年{monthIndex + 1}月</b>
              <button className="calendar-nav" onClick={() => goMonth(1)} aria-label="下个月">›</button>
              <button className="icon-btn calendar-today" onClick={goToday}>今天</button>
            </div>
            <div className="calendar-grid">
              {WEEKDAYS.map(d => <div key={d} className="calendar-weekday">{d}</div>)}
              {dayCells.map((day, i) => {
                if (!day) return <div key={`empty-${i}`} className="calendar-day empty" />
                const key = `${monthYear}-${pad2(monthIndex + 1)}-${pad2(day)}`
                const count = dayCounts[key] || 0
                return (
                  <button
                    type="button" key={key}
                    className={`calendar-day${key === selectedDate ? ' selected' : ''}${key === todayKey ? ' today' : ''}${count ? ' has-tasks' : ''}`}
                    onClick={() => setSelectedDate(key)} aria-pressed={key === selectedDate}>
                    <span className="day-number">{day}</span>
                    {count > 0 && <span className="day-count">{count}</span>}
                  </button>
                )
              })}
            </div>
            <div className="calendar-legend"><span className="legend-dot" />有任务记录的日期会显示数量</div>
          </section>

          <section className="day-tasks">
            <div className="day-tasks-head">
              <div>
                <b>{selectedParts[0]}年{selectedParts[1]}月{selectedParts[2]}日</b>
                <span className="muted"> · 星期{selectedWeekday}</span>
              </div>
              <span className="day-total">{selectedTasks.length} 条记录</span>
            </div>
            {selectedTasks.length === 0 && <div className="day-empty">当日暂无任务记录</div>}
            <div className="task-list">
              {selectedTasks.map(h => (
                <div
                  key={h.id}
                  className={`task-row selectable${job?.id === h.id ? ' active' : ''}`}
                  role="button" tabIndex={0} title="点击查看任务详情"
                  onClick={() => { setJob(h); setJobMsg('') }}
                  onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setJob(h); setJobMsg('') } }}
                >
                  <div className="task-time">{String(h.created || '').slice(11, 16) || '--:--'}</div>
                  <div className="task-main">
                    <div className="task-top">
                      <b>{h.tag || h.id}</b>
                      <span className={`state-pill state-${h.state}`}>{STATE_LABEL[h.state] || h.state}</span>
                    </div>
                    <div className="task-meta" title={h.template}>{fileName(h.template)}</div>
                    <div className="task-meta">
                      {h.created_by_name ? `${h.created_by_name} · ` : ''}
                      {Array.isArray(h.modules) ? `模块 ${h.modules.length} 个` : '全部模块'}
                      {h.out_docx ? ` · ${fileName(h.out_docx)}` : ''}
                      {h.state === 'queued' && h.queue_pos ? ` · 第 ${h.queue_pos} 位` : ''}
                      {h.state === 'running' && h.progress ? ` · ${Math.round(h.progress.pct || 0)}% ${h.progress.stage || ''}` : ''}
                    </div>
                    {h.state === 'error' && h.error && (
                      <div className="task-error">{String(h.error).split('\n').slice(-1)[0].slice(0, 140)}</div>
                    )}
                  </div>
                  <div className="task-actions">
                    {h.state === 'done' && (
                      <>
                        <a className="icon-btn link-btn" href={downloadUrl(h.id, 'docx')} title="下载成稿" onClick={e => e.stopPropagation()}>成稿</a>
                        <a className="icon-btn link-btn" href={downloadUrl(h.id, 'report')} title="下载检查报告" onClick={e => e.stopPropagation()}>报告</a>
                      </>
                    )}
                    {h.state === 'queued' && canManageJob(h) && <button className="icon-btn" onClick={e => { e.stopPropagation(); cancelJob(h.id) }}>取消</button>}
                    {['done', 'error', 'cancelled'].includes(h.state) && canManageJob(h) && (
                      <button className="icon-btn danger" onClick={e => { e.stopPropagation(); deleteJob(h.id) }}>删除</button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
