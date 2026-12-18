import { useEffect, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'

const API = '/api'

export default function DeleteModuleDialog({ moduleName, source = '', sourceName = '当前模块库', onClose, onDeleted }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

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

  const confirm = async () => {
    setBusy(true); setError('')
    let result = null
    try {
      const r = await apiFetch(`${API}/modules/${encodeURIComponent(moduleName)}?source=${encodeURIComponent(source)}`, { method: 'DELETE' })
      let data = {}
      try { data = await r.json() } catch { /* 非 JSON 错误响应 */ }
      if (!r.ok) throw new Error(extractErrorMessage(data, `删除失败（${r.status}）`))
      result = data
    } catch (err) {
      setError(err.message || '删除模块失败')
    } finally {
      setBusy(false)
    }
    if (result) onDeleted?.(result)
  }

  const close = () => { if (!busy) onClose() }

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) close() }}>
      <div className="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="delete-module-title">
        <div className="modal-head confirm-head">
          <span className="confirm-icon" aria-hidden="true">!</span>
          <div>
            <h3 id="delete-module-title">确认删除模块？</h3>
            <p>此操作会从当前模块库移除该模块</p>
          </div>
          <button type="button" className="modal-close" onClick={close} disabled={busy} aria-label="关闭">×</button>
        </div>
        <div className="confirm-body">
          <p>即将从 <b>{sourceName}</b> 删除模块 <b className="confirm-module-name">「{moduleName}」</b>。</p>
          <div className="confirm-warning">
            请再次确认：删除后该模块将从列表、自动匹配与一键成稿的可选清单中移除，版本历史随记录一并删除；原 Word 文件会归档到「模块库备份/deleted」。
          </div>
          {error && <p className="form-error">{error}</p>}
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={close} disabled={busy}>取消</button>
            <button type="button" className="btn danger" onClick={confirm} disabled={busy}>{busy ? '删除中…' : '确认删除'}</button>
          </div>
        </div>
      </div>
    </div>
  )
}
