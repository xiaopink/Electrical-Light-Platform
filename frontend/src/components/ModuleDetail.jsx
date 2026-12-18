import { useEffect, useRef, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'
import { formatFileSize } from '../fileSize'
import DeleteModuleDialog from './DeleteModuleDialog'

const API = '/api'

export default function ModuleDetail({ name, source = '', sourceName = '模块库', currentUser, onBack, onRename, onDeleted }) {
  const [d, setD] = useState(null)
  const [form, setForm] = useState({ version: '', log: '' })
  const [file, setFile] = useState(null)
  const [msg, setMsg] = useState('')
  const [notice, setNotice] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [zoom, setZoom] = useState(false)
  const [thumbError, setThumbError] = useState(false)
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [editingMeta, setEditingMeta] = useState(false)
  const [metaForm, setMetaForm] = useState({ category: '', keeper: '', summary: '', match_title: '' })
  const [metaBusy, setMetaBusy] = useState(false)
  const [metaError, setMetaError] = useState('')
  const [metaCategories, setMetaCategories] = useState([])
  const [metaKeepers, setMetaKeepers] = useState([])
  const fileRef = useRef(null)

  const isAdmin = currentUser?.role === 'admin'
  const myName = String(currentUser?.display_name || '').trim()

  useEffect(() => {
    let cancelled = false
    apiFetch(`${API}/modules/${encodeURIComponent(name)}?source=${encodeURIComponent(source)}`, { cache: 'no-store' })
      .then(r => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then(data => {
        if (cancelled) return
        setD(data)
        setThumbError(false)
        setZoom(false)
        setEditingMeta(false)
      })
      .catch(() => { /* ignore */ })
    return () => { cancelled = true }
  }, [name, source])

  const openMeta = module => {
    setRenaming(false)
    setMsg('')
    setNotice('')
    setMetaError('')
    setMetaForm({
      category: module.category || '',
      keeper: module.keeper || '',
      summary: module.summary || '',
      match_title: module.match_title || '',
    })
    setEditingMeta(true)
    Promise.all([
      apiFetch(`${API}/modules/categories?source=${encodeURIComponent(source)}`, { cache: 'no-store' }).then(r => r.ok ? r.json() : []),
      apiFetch(`${API}/modules/keepers?source=${encodeURIComponent(source)}`, { cache: 'no-store' }).then(r => r.ok ? r.json() : []),
    ]).then(([cats, ks]) => {
      setMetaCategories(Array.isArray(cats) ? cats : [])
      setMetaKeepers(Array.isArray(ks) ? ks : [])
    }).catch(() => { /* 无候选不影响手动输入 */ })
  }

  const saveMeta = async e => {
    e.preventDefault()
    setMetaBusy(true); setMetaError(''); setNotice('')
    try {
      const payload = isAdmin
        ? metaForm
        : { category: metaForm.category, summary: metaForm.summary }
      const r = await apiFetch(`${API}/modules/${encodeURIComponent(d.module.name)}/meta?source=${encodeURIComponent(source)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, String(r.status)))
      setD(data)
      setEditingMeta(false)
      setNotice('模块信息已保存')
    } catch (err) {
      setMetaError('保存失败：' + err.message)
    } finally {
      setMetaBusy(false)
    }
  }

  const rename = async e => {
    e.preventDefault()
    if (!newName.trim()) { setMsg('请输入新的模块名称'); return }
    setBusy(true); setMsg(''); setNotice('')
    try {
      const r = await apiFetch(`${API}/modules/${encodeURIComponent(d.module.name)}/rename?source=${encodeURIComponent(source)}`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newName.trim() }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, String(r.status)))
      setD(data)
      setRenaming(false)
      setNewName('')
      setNotice('模块名称已修改')
      if (onRename) onRename(data.module.name)
    } catch (err) {
      setMsg('改名失败：' + err.message)
    } finally {
      setBusy(false)
    }
  }

  const upload = async e => {
    e.preventDefault()
    if (!form.version.trim()) { setMsg('请填写版本号'); return }
    if (!file) { setMsg('请选择要上传的 .docx 模块文件'); return }
    setBusy(true); setMsg(''); setNotice('')
    try {
      const params = new URLSearchParams({
        version: form.version.trim(),
        log: form.log.trim(),
        filename: file.name,
      })
      const r = await apiFetch(`${API}/modules/${encodeURIComponent(d.module.name)}/versions/upload?${params}&source=${encodeURIComponent(source)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' },
        body: file,
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, String(r.status)))
      setD(data)
      setForm({ version: '', log: '' })
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      setNotice(`版本 ${data.module.active_version} 已上传并覆盖当前模块文件`)
    } catch (err) {
      setMsg('上传失败：' + err.message)
    } finally {
      setBusy(false)
    }
  }

  const rollback = async () => {
    const target = d.rollback
    if (!target) return
    if (!window.confirm(`确定回滚到 ${target.version} 吗？\n当前上传的文件会被上一版覆盖，回滚备份仅保留一轮。`)) return
    setBusy(true); setMsg(''); setNotice('')
    try {
      const r = await apiFetch(`${API}/modules/${encodeURIComponent(d.module.name)}/rollback?source=${encodeURIComponent(source)}`, { method: 'POST' })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, String(r.status)))
      setD(data)
      setNotice(`已回滚到版本 ${data.module.active_version}`)
    } catch (err) {
      setMsg('回滚失败：' + err.message)
    } finally {
      setBusy(false)
    }
  }

  if (!d) return <div className="card glass-top">加载中…</div>
  const m = d.module
  const isOwner = Boolean(myName && m.keeper && m.keeper.trim() === myName)
  const canMaintain = isAdmin || isOwner
  const thumbKey = `${m.active_version}-${m.file}-${m.size_kb}-${m.updated_at}`
  const thumbUrl = `${API}/modules/${encodeURIComponent(m.name)}/thumbnail?source=${encodeURIComponent(source)}&v=${encodeURIComponent(thumbKey)}`

  return (
    <div>
      <span className="back" onClick={onBack}>← 返回列表</span>
      <div className="card glass-top">
        <div className="module-overview">
          <div className="module-overview-main">
            <div className="module-title-row">
              {renaming && isAdmin ? (
                <form className="rename-form" onSubmit={rename}>
                  <input autoFocus value={newName} onChange={e => setNewName(e.target.value)} placeholder="输入新的模块名称" />
                  <button className="btn" type="submit" disabled={busy}>保存</button>
                  <button className="btn secondary" type="button" disabled={busy} onClick={() => { setRenaming(false); setNewName('') }}>取消</button>
                </form>
              ) : (
                <>
                  <h2>{m.name}</h2>
                  {isOwner && <span className="mine-badge">我负责</span>}
                  {isAdmin && (
                    <button className="icon-btn" onClick={() => { setEditingMeta(false); setMetaError(''); setRenaming(true); setNewName(m.name); setMsg(''); setNotice('') }}>✎ 修改名称</button>
                  )}
                  {canMaintain && !editingMeta && (
                    <button className="icon-btn" type="button" onClick={() => openMeta(m)}>✎ 编辑信息</button>
                  )}
                  {isAdmin && (
                    <button className="icon-btn danger module-delete-btn" type="button" onClick={() => { setDeleteOpen(true); setMsg(''); setNotice('') }}>删除模块</button>
                  )}
                </>
              )}
            </div>
            {!canMaintain && (
              <div className="readonly-banner">
                当前为只读模式：此模块由 <b>{m.keeper || '未指定'}</b> 负责维护，您可查看详情与历史记录并在一键成稿中引用。
              </div>
            )}
            {notice && <div className="success-note">✓ {notice}</div>}
            {editingMeta && canMaintain ? (
              <form className="meta-edit-form" onSubmit={saveMeta}>
                <div className="meta-form-grid">
                  <label><span className="field-label">分类</span>
                    <input list="meta-category-options" autoFocus value={metaForm.category} maxLength={40}
                      placeholder="留空为「待分类」" onChange={e => setMetaForm({ ...metaForm, category: e.target.value })} />
                    <datalist id="meta-category-options">{metaCategories.map(c => <option key={c} value={c} />)}</datalist>
                  </label>
                  <label>
                    <span className="field-label">维护人 {!isAdmin && <span className="optional">仅超管可改</span>}</span>
                    <input
                      list="meta-keeper-options"
                      value={metaForm.keeper}
                      maxLength={40}
                      disabled={!isAdmin}
                      placeholder="留空为「待指定」"
                      onChange={e => setMetaForm({ ...metaForm, keeper: e.target.value })}
                    />
                    <datalist id="meta-keeper-options">{metaKeepers.map(k => <option key={k} value={k} />)}</datalist>
                  </label>
                </div>
                <label>
                  <span className="field-label">匹配标题 {!isAdmin && <span className="optional">仅超管可改</span>}</span>
                  <input
                    value={metaForm.match_title}
                    maxLength={120}
                    disabled={!isAdmin}
                    placeholder="用于匹配模板章节；留空时按模块名称匹配"
                    onChange={e => setMetaForm({ ...metaForm, match_title: e.target.value })}
                  />
                </label>
                <label><span className="field-label">概要</span>
                  <textarea rows={2} maxLength={1000} value={metaForm.summary} placeholder="模块内容与适用场景说明"
                    onChange={e => setMetaForm({ ...metaForm, summary: e.target.value })} />
                </label>
                {metaError && <p className="form-error">{metaError}</p>}
                <div className="upload-actions">
                  <button className="btn" type="submit" disabled={metaBusy}>{metaBusy ? '保存中…' : '保存信息'}</button>
                  <button className="btn secondary" type="button" disabled={metaBusy}
                    onClick={() => { setEditingMeta(false); setMetaError('') }}>取消</button>
                  <span className="muted">
                    {isAdmin ? '分类、维护人、概要与匹配标题会同步写入清单与数据库。' : '分类与概要会同步写入清单与数据库。'}
                  </span>
                </div>
              </form>
            ) : (
              <>
                <div className="filters">
                  <span className="badge">{m.category}</span>
                  <span>当前版本：<b>{m.active_version || 'v1'}</b></span>
                  <span>维护人：<b>{m.keeper || '—'}</b></span>
                  <span>匹配标题：<b>{m.match_title || '（按模块名称匹配）'}</b></span>
                  <span>更新日期：<b>{m.updated_at}</b></span>
                  <span>文件：{m.file}</span>
                </div>
                {m.summary && m.summary !== '(待提炼)' && <p className="muted">概要：{m.summary}</p>}
              </>
            )}
            <div className="stats">
              <span>字数 <b>{m.words}</b></span><span>图片 <b>{m.images}</b></span>
              <span>表格 <b>{m.tables}</b></span><span>文件容量 <b>{formatFileSize(m.size_kb)}</b></span>
            </div>
          </div>

          <div className="module-thumb-panel">
            <div className="module-thumb-label"><b>内容缩略图</b><span>首页预览 · 点击放大</span></div>
            {thumbError ? (
              <div className="module-thumb-fallback">缩略图暂不可用</div>
            ) : (
              <button type="button" className="module-thumb" onClick={() => setZoom(true)} title="点击查看大图">
                <img key={thumbKey} src={thumbUrl} alt={`${m.name} 首页缩略图`} onError={() => setThumbError(true)} />
              </button>
            )}
          </div>
        </div>
      </div>

      {canMaintain && (
        <div className="card glass-top">
          <h3 style={{ marginTop: 0 }}>上传新版本（自动覆盖当前模块文件）</h3>
          <form onSubmit={upload}>
            <div className="version-form-grid">
              <label>版本号 <input placeholder="例如 v2" value={form.version} onChange={e => setForm({ ...form, version: e.target.value })} /></label>
              <label>操作人（自动记录）
                <input value={myName || '—'} disabled readOnly />
              </label>
              <label className="file-upload-label">模块文件（.docx）
                <input
                  ref={fileRef} type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                  onChange={e => setFile(e.target.files?.[0] || null)} />
                <span className="file-upload-name">{file ? `${file.name} · ${formatFileSize(file.size / 1024)}` : '点击选择要覆盖上传的 Word 文档'}</span>
              </label>
            </div>
            <label>更新日志</label>
            <textarea rows={2} placeholder="说明本次更新的主要内容" value={form.log} onChange={e => setForm({ ...form, log: e.target.value })} />
            <div className="upload-actions">
              <button className="btn" type="submit" disabled={busy}>{busy ? '上传并同步中…' : '上传并覆盖当前版本'}</button>
              <span className="muted">上传成功后旧文件自动备份，可执行一次一键回滚。</span>
            </div>
          </form>
          {msg && <p className="form-error">{msg}</p>}
          {d.rollback && (
            <div className="rollback-banner">
              <div>
                <b>可一键回滚至 {d.rollback.version}</b>
                <span className="muted"> · 备份时间 {d.rollback.created_at}，当前文件 {m.file}</span>
              </div>
              <button className="btn secondary" type="button" disabled={busy} onClick={rollback}>↩ 一键回滚</button>
            </div>
          )}
        </div>
      )}

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>版本历史（{d.versions.length}）</h3>
        {d.versions.map((v, i) => (
          <div key={v.id} className={`version-item version-history-item${v.active ? ' active' : ''}`}>
            <span className="seq">{i + 1}.</span>
            <b>{v.version}</b>
            {v.active && <span className="badge version-active-badge">当前生效</span>}
            <span>· {v.updated_at} · {v.keeper || '—'}</span>
            {v.file && <span className="muted"> · {v.file}</span>}
            {v.log && <div className="version-log">{v.log}</div>}
          </div>
        ))}
      </div>

      <div className="card glass-top">
        <h3 style={{ marginTop: 0 }}>更新日志（{d.logs.length}）</h3>
        {d.logs.map((l, i) => (
          <div key={l.id} className="log-item">
            <span className="seq">{i + 1}.</span><span className="muted">{l.created_at}</span>{l.detail}
          </div>
        ))}
      </div>

      {zoom && !thumbError && (
        <div className="preview-modal" onClick={() => setZoom(false)}>
          <div className="preview-modal-card" onClick={e => e.stopPropagation()}>
            <div className="preview-modal-head"><b>{m.name}</b><button className="icon-btn" onClick={() => setZoom(false)}>关闭</button></div>
            <img src={thumbUrl} alt={`${m.name} 首页预览`} />
          </div>
        </div>
      )}
      {deleteOpen && isAdmin && (
        <DeleteModuleDialog
          moduleName={m.name} source={source} sourceName={sourceName}
          onClose={() => setDeleteOpen(false)} onDeleted={() => { setDeleteOpen(false); onDeleted?.() }}
        />
      )}
    </div>
  )
}
