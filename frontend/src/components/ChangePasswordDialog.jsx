import { useEffect, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'

export default function ChangePasswordDialog({ onClose, onChanged }) {
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const onKey = e => { if (e.key === 'Escape' && !busy) onClose() }
    window.addEventListener('keydown', onKey)
    return () => {
      document.body.style.overflow = prev
      window.removeEventListener('keydown', onKey)
    }
  }, [busy, onClose])

  const hasLength = newPassword.length >= 8 && newPassword.length <= 72
  const hasLetter = /[A-Za-z]/.test(newPassword)
  const hasDigit = /[0-9]/.test(newPassword)
  const matches = Boolean(newPassword) && newPassword === confirmPassword
  const valid = Boolean(oldPassword) && hasLength && hasLetter && hasDigit && matches

  const submit = async e => {
    e.preventDefault()
    if (!valid) {
      setError('请填写原密码，并按规则设置一致的新密码')
      return
    }
    setBusy(true)
    setError('')
    try {
      const r = await apiFetch('/api/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ old_password: oldPassword, new_password: newPassword }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) {
        setError(extractErrorMessage(data, `修改失败（${r.status}）`))
        return
      }
      onChanged?.(data.user)
    } catch (err) {
      setError('修改失败：' + err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose() }}>
      <div className="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="change-pwd-title">
        <div className="modal-head">
          <div>
            <h3 id="change-pwd-title">修改登录密码</h3>
            <p>修改后其他设备的登录会话会自动失效</p>
          </div>
          <button type="button" className="modal-close" onClick={onClose} disabled={busy} aria-label="关闭">×</button>
        </div>
        <form className="add-module-form" onSubmit={submit}>
          <label><span className="field-label">当前密码 <span className="req">*</span></span>
            <input type="password" autoFocus autoComplete="current-password" value={oldPassword}
              onChange={e => setOldPassword(e.target.value)} disabled={busy} />
          </label>
          <label><span className="field-label">新密码 <span className="req">*</span></span>
            <input type="password" autoComplete="new-password" placeholder="至少 8 位，需同时包含字母和数字"
              value={newPassword} onChange={e => setNewPassword(e.target.value)} disabled={busy} />
          </label>
          <label><span className="field-label">确认新密码 <span className="req">*</span></span>
            <input type="password" autoComplete="new-password" placeholder="再次输入新密码"
              value={confirmPassword} onChange={e => setConfirmPassword(e.target.value)} disabled={busy} />
          </label>
          <div className="pwd-rules">
            <span className={hasLength ? 'ok' : ''}>{hasLength ? '✓' : '○'} 8~72 位</span>
            <span className={hasLetter ? 'ok' : ''}>{hasLetter ? '✓' : '○'} 含字母</span>
            <span className={hasDigit ? 'ok' : ''}>{hasDigit ? '✓' : '○'} 含数字</span>
            <span className={matches ? 'ok' : ''}>{matches ? '✓' : '○'} 两次一致</span>
          </div>
          {error && <p className="form-error">{error}</p>}
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={onClose} disabled={busy}>取消</button>
            <button type="submit" className="btn primary" disabled={busy || !valid}>{busy ? '提交中…' : '确认修改'}</button>
          </div>
        </form>
      </div>
    </div>
  )
}
