import { useEffect, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'

function EyeIcon({ visible }) {
  if (visible) {
    return (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a21.8 21.8 0 0 1 5.06-6.94" />
        <path d="M9.9 4.24A10.94 10.94 0 0 1 12 4c7 0 11 8 11 8a21.8 21.8 0 0 1-2.16 3.19" />
        <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" />
        <path d="M1 1l22 22" />
      </svg>
    )
  }
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12Z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  )
}

export default function LoginView({ version, onLogin }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPwd, setShowPwd] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [lockSeconds, setLockSeconds] = useState(0)

  useEffect(() => {
    if (lockSeconds <= 0) return
    const timer = setInterval(() => {
      setLockSeconds(prev => (prev > 1 ? prev - 1 : 0))
    }, 1000)
    return () => clearInterval(timer)
  }, [lockSeconds])

  const submit = async e => {
    e.preventDefault()
    const u = username.trim()
    if (!u || !password) {
      setError('请输入登录账号和密码')
      return
    }
    setBusy(true)
    setError('')
    try {
      const r = await apiFetch('/api/auth/login', {
        method: 'POST',
        skipAuthRedirect: true,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: u, password }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) {
        if (r.status === 429 && data?.detail?.retry_after) {
          setLockSeconds(Number(data.detail.retry_after) || 60)
        }
        setError(extractErrorMessage(data, `登录失败（${r.status}）`))
        return
      }
      setLockSeconds(0)
      onLogin?.(data.user)
    } catch (err) {
      setError('无法连接服务端：' + (err.message || '网络异常'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <aside className="auth-brand">
          <div className="auth-brand-grid" aria-hidden="true" />
          <div className="auth-brand-top">
            <span className="auth-brand-pill">GRID BIDDING PLATFORM</span>
            <h1>售前轻量化平台</h1>
            <p className="auth-brand-sub">电网投标技术文件自动生成与团队模块协同管理</p>
          </div>

          <ul className="auth-features">
            <li>
              <span className="auth-feat-icon" aria-hidden="true">01</span>
              <div>
                <b>H1 模块协同管理</b>
                <span>按章节维护技术标书模块，支持版本回滚与首页预览</span>
              </div>
            </li>
            <li>
              <span className="auth-feat-icon" aria-hidden="true">02</span>
              <div>
                <b>OOXML 保格式自动成稿</b>
                <span>自动重映射样式与编号，批量回填并生成质量检查报告</span>
              </div>
            </li>
            <li>
              <span className="auth-feat-icon" aria-hidden="true">03</span>
              <div>
                <b>角色权限与版本审计</b>
                <span>按归属精细管控模块维护权，每次上传变更均可追溯</span>
              </div>
            </li>
          </ul>

          <div className="auth-brand-foot">
            <span>当前版本 <b>v{version}</b></span>
            <span>团队内网协作版</span>
          </div>
        </aside>

        <section className="auth-form-pane">
          <div className="auth-form-head">
            <h2>团队登录</h2>
            <p>使用分配的团队账号进入模块库与一键成稿工作台</p>
          </div>

          <form className="auth-form" onSubmit={submit}>
            <label>
              <span>登录账号</span>
              <input
                autoFocus
                autoComplete="username"
                placeholder="请输入登录账号（如 admin）"
                value={username}
                onChange={e => setUsername(e.target.value)}
                disabled={busy}
              />
            </label>

            <label>
              <span>登录密码</span>
              <div className="pwd-input-wrap">
                <input
                  type={showPwd ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="请输入密码"
                  value={password}
                  onChange={e => setPassword(e.target.value)}
                  disabled={busy}
                />
                <button
                  type="button"
                  className="pwd-toggle"
                  onClick={() => setShowPwd(v => !v)}
                  aria-label={showPwd ? '隐藏密码' : '显示密码'}
                  title={showPwd ? '隐藏密码' : '显示密码'}
                >
                  <EyeIcon visible={showPwd} />
                </button>
              </div>
            </label>

            {error && (
              <div className="auth-error" role="alert">
                {lockSeconds > 0 ? `登录失败次数过多，请 ${lockSeconds} 秒后重试` : error}
              </div>
            )}

            <button className="btn primary auth-submit" type="submit" disabled={busy || lockSeconds > 0}>
              {busy ? '正在验证身份…' : lockSeconds > 0 ? `请稍候 (${lockSeconds}s)` : '登录'}
            </button>
          </form>

          <p className="auth-foot-note">账号由超级管理员统一开通，忘记密码请联系管理员重置。</p>
        </section>
      </div>
    </div>
  )
}
