import { useEffect, useRef, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'
import { formatFileSize } from '../fileSize'

const API = '/api'

export default function AddModuleDialog({ source = '', sourceName = '模块库', categories = [], keepers = [], onClose, onAdded }) {
  const [form, setForm] = useState({ name: '', category: '', keeper: '', summary: '' })
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fileRef = useRef(null)

  useEffect(() => {
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = e => { if (e.key === 'Escape' && !busy) onClose() }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = previousOverflow
      window.removeEventListener('keydown', onKey)
    }
  }, [busy, onClose])

  const chooseFile = e => {
    const next = e.target.files?.[0] || null
    setFile(next)
    setError('')
    if (next && !form.name.trim()) {
      setForm(prev => ({ ...prev, name: next.name.replace(/\.docx$/i, '') }))
    }
  }

  const submit = async e => {
    e.preventDefault()
    const name = form.name.trim()
    if (!name) { setError('请填写模块名称'); return }
    if (!file) { setError('请选择要上传的 .docx 模块文件'); return }
    if (!/\.docx$/i.test(file.name)) { setError('仅支持上传 .docx 模块文件'); return }
    setBusy(true); setError('')
    try {
      const params = new URLSearchParams({
        name,
        category: form.category.trim(),
        keeper: form.keeper.trim(),
        summary: form.summary.trim(),
        filename: file.name,
        source,
      })
      const r = await apiFetch(`${API}/modules?${params}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' },
        body: file,
      })
      let data = {}
      try { data = await r.json() } catch { /* 非 JSON 错误响应 */ }
      if (!r.ok) throw new Error(extractErrorMessage(data, `上传失败（${r.status}）`))
      onAdded?.(data)
    } catch (err) {
      setError(err.message || '新增模块失败')
    } finally {
      setBusy(false)
    }
  }

  const close = () => { if (!busy) onClose() }

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) close() }}>
      <div className="modal-card" role="dialog" aria-modal="true" aria-labelledby="add-module-title">
        <div className="modal-head">
          <div>
            <h3 id="add-module-title">新增模块</h3>
            <p>上传 Word 模块文件并填写库内信息，将加入「{sourceName}」</p>
          </div>
          <button type="button" className="modal-close" onClick={close} disabled={busy} aria-label="关闭">×</button>
        </div>
        <form className="add-module-form" onSubmit={submit}>
          <div className="form-grid-2">
            <label><span className="field-label">模块名称 <span className="req">*</span></span>
              <input autoFocus value={form.name} maxLength={80} placeholder="例如：售后服务保障及承诺"
                onChange={e => setForm({ ...form, name: e.target.value })} />
            </label>
            <label className="file-upload-label"><span className="field-label">模块文件（.docx）<span className="req">*</span></span>
              <input
                ref={fileRef} type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                onChange={chooseFile} />
              <span className="file-upload-name">{file ? `${file.name} · ${formatFileSize(file.size / 1024)}` : '点击选择 Word 文档，最大 512 MB'}</span>
            </label>
          </div>
          <div className="form-grid-2">
            <label><span className="field-label">分类 <span className="optional">可选</span></span>
              <input list="add-module-categories" value={form.category} maxLength={40} placeholder="选择或输入分类，留空为「待分类」"
                onChange={e => setForm({ ...form, category: e.target.value })} />
              <datalist id="add-module-categories">
                {categories.map(c => <option key={c} value={c} />)}
              </datalist>
            </label>
            <label><span className="field-label">维护人 <span className="optional">可选</span></span>
              <input list="add-module-keepers" value={form.keeper} maxLength={40} placeholder="选择或输入维护人，留空为「待指定」"
                onChange={e => setForm({ ...form, keeper: e.target.value })} />
              <datalist id="add-module-keepers">
                {keepers.map(k => <option key={k} value={k} />)}
              </datalist>
            </label>
          </div>
          <label><span className="field-label">概要 <span className="optional">可选</span></span>
            <textarea rows={2} maxLength={1000} value={form.summary} placeholder="简要说明模块内容和适用场景，留空将自动生成"
              onChange={e => setForm({ ...form, summary: e.target.value })} />
          </label>
          {error && <p className="form-error">{error}</p>}
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={close} disabled={busy}>取消</button>
            <button type="submit" className="btn" disabled={busy}>{busy ? '上传并入库中…' : '上传并新增模块'}</button>
          </div>
        </form>
      </div>
    </div>
  )
}
