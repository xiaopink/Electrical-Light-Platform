import { useEffect, useRef, useState } from 'react'
import { apiFetch, setUnauthorizedHandler } from './api'
import ModuleList from './components/ModuleList'
import ModuleDetail from './components/ModuleDetail'
import FillView from './components/FillView'
import LoginView from './components/LoginView'
import ForcePasswordView from './components/ForcePasswordView'
import ChangePasswordDialog from './components/ChangePasswordDialog'
import UserManageView from './components/UserManageView'
import pkg from '../package.json'

const API = '/api'
const APP_VERSION = pkg.version

function SourceIcon({ id }) {
  if (id === 'cloud') {
    return (
      <svg className="source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M7.4 18.5h9.2a4.4 4.4 0 0 0 .6-8.76A6.1 6.1 0 0 0 5.5 9.2a4.7 4.7 0 0 0 1.9 9.3Z" />
      </svg>
    )
  }
  return (
    <svg className="source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3.5" y="4" width="17" height="6.5" rx="2" />
      <rect x="3.5" y="13.5" width="17" height="6.5" rx="2" />
      <path d="M7 7.25h.01M7 16.75h.01M11 7.25h4M11 16.75h4" />
    </svg>
  )
}

export default function App() {
  const [authReady, setAuthReady] = useState(false)
  const [user, setUser] = useState(null)
  const [page, setPage] = useState('modules')
  const [selected, setSelected] = useState(null)
  const [health, setHealth] = useState(null)
  const [source, setSource] = useState(() => localStorage.getItem('module_source') || 'local')
  const [menuOpen, setMenuOpen] = useState(false)
  const [pwDialogOpen, setPwDialogOpen] = useState(false)
  const menuRef = useRef(null)

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null)
      setHealth(null)
      setSelected(null)
      setMenuOpen(false)
      setPwDialogOpen(false)
    })
    return () => setUnauthorizedHandler(null)
  }, [])

  useEffect(() => {
    let active = true
    apiFetch(`${API}/auth/me`, { cache: 'no-store' })
      .then(async r => {
        if (!active) return
        if (r.ok) {
          const data = await r.json()
          setUser(data.user || null)
        } else {
          setUser(null)
        }
      })
      .catch(() => { if (active) setUser(null) })
      .finally(() => { if (active) setAuthReady(true) })
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!menuOpen) return
    const onDocClick = e => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setMenuOpen(false)
      }
    }
    const onKey = e => { if (e.key === 'Escape') setMenuOpen(false) }
    document.addEventListener('mousedown', onDocClick)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDocClick)
      window.removeEventListener('keydown', onKey)
    }
  }, [menuOpen])

  const isAdmin = user?.role === 'admin'
  const effectiveSource = isAdmin ? source : 'local'

  useEffect(() => {
    if (!user || user.must_change_password) return
    let active = true
    apiFetch(`${API}/health?source=${encodeURIComponent(effectiveSource)}`, { cache: 'no-store' })
      .then(r => r.json())
      .then(data => {
        if (!active) return
        setHealth(data)
        if (isAdmin && data.source && data.source !== source) {
          localStorage.setItem('module_source', data.source)
          setSource(data.source)
        }
      })
      .catch(() => {
        if (active) setHealth({ status: '后端未启动' })
      })
    return () => { active = false }
  }, [user, effectiveSource, isAdmin, source])

  const handleLogin = loggedInUser => {
    setUser(loggedInUser)
    setPage('modules')
    setSelected(null)
    if (loggedInUser.role !== 'admin') {
      setSource('local')
      localStorage.setItem('module_source', 'local')
    }
  }

  const handleLogout = async () => {
    setMenuOpen(false)
    try {
      await apiFetch(`${API}/auth/logout`, { method: 'POST' })
    } catch { /* ignore */ }
    setUser(null)
    setHealth(null)
    setSelected(null)
    setPage('modules')
  }

  const switchSource = id => {
    if (!isAdmin) return
    localStorage.setItem('module_source', id)
    setSource(id)
    setSelected(null)
  }

  if (!authReady) {
    return (
      <div className="auth-shell">
        <div className="auth-loading">正在验证登录状态…</div>
      </div>
    )
  }

  if (!user) {
    return <LoginView version={APP_VERSION} onLogin={handleLogin} />
  }

  if (user.must_change_password) {
    return (
      <ForcePasswordView
        user={user}
        onChanged={updatedUser => setUser(updatedUser)}
        onLogout={handleLogout}
      />
    )
  }

  const sourceName = (health?.sources || []).find(s => s.id === effectiveSource)?.name || (effectiveSource === 'cloud' ? '网盘模块库' : '本地模块库')
  const sourceAvailable = (health?.sources || []).find(s => s.id === effectiveSource)?.available
  const activePage = !isAdmin && page === 'users' ? 'modules' : page

  return (
    <div>
      <header className="top">
        <h1>售前轻量化平台</h1>
        <nav className="nav">
          <button className={activePage === 'modules' ? 'tab on' : 'tab'} onClick={() => setPage('modules')}>模块库</button>
          <button className={activePage === 'fill' ? 'tab on' : 'tab'} onClick={() => setPage('fill')}>一键成稿</button>
          {isAdmin && (
            <button className={activePage === 'users' ? 'tab on' : 'tab'} onClick={() => setPage('users')}>用户管理</button>
          )}
        </nav>
        {isAdmin && (
          <div className="source-switch" role="group" aria-label="切换模块库来源">
            {(health?.sources || [{ id: 'local', name: '本地模块库' }, { id: 'cloud', name: '网盘模块库' }]).map(s => (
              <button
                key={s.id}
                type="button"
                className={`source-btn${effectiveSource === s.id ? ' on' : ''}`}
                aria-pressed={effectiveSource === s.id}
                title={s.available === false ? `${s.name}（未连接）` : s.name}
                onClick={() => switchSource(s.id)}
              >
                <SourceIcon id={s.id} />
                <span>{s.name}</span>
                {s.available === false && (
                  <span className="source-status"><span className="status-dot" />未连接</span>
                )}
              </button>
            ))}
          </div>
        )}
        <span className="sub">
          <b style={{ color: '#7fe3ff' }}>v{APP_VERSION}</b>
          {health ? ` · ${health.status === 'ok' ? `${health.modules} 模块` : '后端未连接'}` : ''}
        </span>
        <div className="user-menu-wrap" ref={menuRef}>
          <button
            type="button"
            className="user-capsule"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(v => !v)}
          >
            <span className={`capsule-avatar${isAdmin ? ' admin' : ''}`}>
              {String(user.display_name || user.username || '?').slice(0, 1).toUpperCase()}
            </span>
            <span className="capsule-name">{user.display_name}</span>
            <span className={`capsule-role${isAdmin ? ' admin' : ''}`}>{isAdmin ? '超管' : '成员'}</span>
            <span className="capsule-caret" aria-hidden="true">▾</span>
          </button>
          {menuOpen && (
            <div className="user-dropdown" role="menu">
              <div className="user-dropdown-head">
                <b>{user.display_name}</b>
                <span>@{user.username} · {isAdmin ? '超级管理员' : '团队成员'}</span>
              </div>
              <button
                type="button"
                className="user-dropdown-item"
                role="menuitem"
                onClick={() => { setMenuOpen(false); setPwDialogOpen(true) }}
              >
                修改密码
              </button>
              <button
                type="button"
                className="user-dropdown-item danger"
                role="menuitem"
                onClick={handleLogout}
              >
                退出登录
              </button>
            </div>
          )}
        </div>
      </header>
      <main>
        {activePage === 'users' && isAdmin
          ? <UserManageView currentUser={user} source={effectiveSource} onUserUpdated={setUser} />
          : activePage === 'fill'
            ? <FillView source={effectiveSource} currentUser={user} />
            : selected
              ? (
                <ModuleDetail
                  name={selected}
                  source={effectiveSource}
                  sourceName={sourceName}
                  currentUser={user}
                  onBack={() => setSelected(null)}
                  onRename={setSelected}
                  onDeleted={() => setSelected(null)}
                />
              )
              : (
                <ModuleList
                  key={effectiveSource}
                  source={effectiveSource}
                  sourceName={sourceName}
                  sourceAvailable={sourceAvailable}
                  currentUser={user}
                  onSelect={setSelected}
                />
              )}
        <footer className="foot">
          <span>售前轻量化平台 <b>v{APP_VERSION}</b>{effectiveSource ? ` · 当前来源：${sourceName}` : ''} · 当前用户：{user.display_name}</span>
        </footer>
      </main>
      {pwDialogOpen && (
        <ChangePasswordDialog
          onClose={() => setPwDialogOpen(false)}
          onChanged={updatedUser => {
            if (updatedUser) setUser(updatedUser)
            setPwDialogOpen(false)
          }}
        />
      )}
    </div>
  )
}
