import { useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'

export default function ForcePasswordView({ user, onChanged, onLogout }) {
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const hasLength = newPassword.length >= 8 && newPassword.length <= 72
  const hasLetter = /[A-Za-z]/.test(newPassword)
  const hasDigit = /[0-9]/.test(newPassword)
  const matches = Boolean(newPassword) && newPassword === confirmPassword
  const valid = hasLength && hasLetter && hasDigit && matches

  const submit = async e => {
    e.preventDefault()
    if (!valid) {
      setError('请按下方规则设置新密码并确认一致')
      return
    }
    setBusy(true)
    setError('')
    try {
      const r = await apiFetch('/api/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_password: newPassword }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) {
        setError(extractErrorMessage(data, `修改密码失败（${r.status}）`))
        return
      }
      onChanged?.(data.user)
    } catch (err) {
      setError('修改密码失败：' + err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-shell">
      <div className="card glass-top force-pwd-card">
        <div className="force-pwd-head">
          <span className="badge">首次登录安全设置</span>
          <h2>请设置你的新密码</h2>
          <p className="muted">
            欢迎，<b>{user?.display_name}</b>（{user?.username}）。为保障团队模块库安全，请先修改初始密码后再进入平台。
          </p>
        </div>

        <form className="auth-form" onSubmit={submit}>
          <label>
            <span>新密码</span>
            <input
              type="password"
              autoFocus
              autoComplete="new-password"
              placeholder="至少 8 位，需同时包含字母和数字"
              value={newPassword}
              onChange={e => setNewPassword(e.target.value)}
              disabled={busy}
            />
          </label>
          <label>
            <span>确认新密码</span>
            <input
              type="password"
              autoComplete="new-password"
              placeholder="再次输入新密码"
              value={confirmPassword}
              onChange={e => setConfirmPassword(e.target.value)}
              disabled={busy}
            />
          </label>

          <div className="pwd-rules">
            <span className={hasLength ? 'ok' : ''}>{hasLength ? '✓' : '○'} 长度 8~72 位</span>
            <span className={hasLetter ? 'ok' : ''}>{hasLetter ? '✓' : '○'} 包含字母</span>
            <span className={hasDigit ? 'ok' : ''}>{hasDigit ? '✓' : '○'} 包含数字</span>
            <span className={matches ? 'ok' : ''}>{matches ? '✓' : '○'} 两次输入一致</span>
          </div>

          {error && <div className="auth-error">{error}</div>}

          <div className="force-pwd-actions">
            <button type="button" className="btn secondary" onClick={onLogout} disabled={busy}>退出登录</button>
            <button type="submit" className="btn primary" disabled={busy || !valid}>
              {busy ? '保存中…' : '保存并进入平台'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
