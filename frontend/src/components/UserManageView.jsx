import { useCallback, useEffect, useMemo, useState } from 'react'
import { apiFetch, extractErrorMessage } from '../api'

function initials(name) {
  const s = String(name || '').trim()
  if (!s) return '?'
  return s.slice(0, 1).toUpperCase()
}

function PasswordResultModal({ info, onClose }) {
  const [copied, setCopied] = useState(false)
  const copyText = `售前轻量化平台登录信息\n姓名：${info.display_name}\n账号：${info.username}\n初始密码：${info.password}\n（首次登录后需修改密码）`

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(copyText)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      const el = document.createElement('textarea')
      el.value = copyText
      document.body.appendChild(el)
      el.select()
      document.execCommand('copy')
      document.body.removeChild(el)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) onClose() }}>
      <div className="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="pw-result-title">
        <div className="modal-head">
          <div>
            <h3 id="pw-result-title">{info.title}</h3>
            <p>请立即复制并发送给成员，关闭后无法再次查看明文密码</p>
          </div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="关闭">×</button>
        </div>
        <div className="confirm-body">
          <div className="cred-box">
            <div className="cred-row"><span>展示姓名</span><b>{info.display_name}</b></div>
            <div className="cred-row"><span>登录账号</span><code>{info.username}</code></div>
            <div className="cred-row"><span>一次性密码</span><code className="cred-pw">{info.password}</code></div>
          </div>
          <div className="confirm-warning">
            该成员下次登录时将被强制要求修改密码。若密码遗失，可随时点击「重置密码」重新生成。
          </div>
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={handleCopy}>
              {copied ? '✓ 已复制登录信息' : '复制账号与密码'}
            </button>
            <button type="button" className="btn" onClick={onClose}>我已保存</button>
          </div>
        </div>
      </div>
    </div>
  )
}

function TransferModulesModal({ source, users, onClose, onTransferred }) {
  const [modules, setModules] = useState([])
  const [loading, setLoading] = useState(true)
  const [filterKeeper, setFilterKeeper] = useState('')
  const [q, setQ] = useState('')
  const [selected, setSelected] = useState([])
  const [targetKeeper, setTargetKeeper] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    apiFetch(`/api/modules?source=${encodeURIComponent(source)}`, { cache: 'no-store' })
      .then(r => r.json())
      .then(data => {
        if (!active) return
        setModules(Array.isArray(data.items) ? data.items : [])
      })
      .catch(() => { if (active) setError('加载模块列表失败') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [source])

  const keeperOptions = useMemo(() => {
    const set = new Set()
    modules.forEach(m => { if (m.keeper) set.add(m.keeper) })
    return [...set]
  }, [modules])

  const targetOptions = useMemo(() => {
    const names = new Set()
    users.filter(u => u.is_active).forEach(u => names.add(u.display_name))
    keeperOptions.forEach(k => { if (k && k !== '待指定') names.add(k) })
    return [...names]
  }, [users, keeperOptions])

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return modules.filter(m => {
      if (filterKeeper && (m.keeper || '') !== filterKeeper) return false
      if (kw && !m.name.toLowerCase().includes(kw) && !(m.keeper || '').toLowerCase().includes(kw)) return false
      return true
    })
  }, [modules, filterKeeper, q])

  const toggle = name => {
    setSelected(prev => prev.includes(name) ? prev.filter(x => x !== name) : [...prev, name])
  }

  const selectAllFiltered = () => {
    const next = new Set(selected)
    filtered.forEach(m => next.add(m.name))
    setSelected([...next])
  }

  const submit = async e => {
    e.preventDefault()
    if (!selected.length) { setError('请至少选择一个要转交的模块'); return }
    if (!targetKeeper.trim()) { setError('请填写或选择目标维护人'); return }
    setBusy(true); setError('')
    try {
      const r = await apiFetch('/api/admin/modules/transfer', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          module_names: selected,
          target_keeper: targetKeeper.trim(),
          source,
        }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(data, `转交失败（${r.status}）`))
      onTransferred(data)
    } catch (err) {
      setError(err.message || '批量转交失败')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !busy) onClose() }}>
      <div className="modal-card" role="dialog" aria-modal="true" aria-labelledby="transfer-title">
        <div className="modal-head">
          <div>
            <h3 id="transfer-title">批量转交模块归属</h3>
            <p>原子更新模块清单与数据库，并自动记录变更日志</p>
          </div>
          <button type="button" className="modal-close" onClick={onClose} disabled={busy} aria-label="关闭">×</button>
        </div>
        <form className="add-module-form" onSubmit={submit}>
          <div className="form-grid-2">
            <label>
              <span className="field-label">按原维护人筛选</span>
              <select value={filterKeeper} onChange={e => setFilterKeeper(e.target.value)}>
                <option value="">全部维护人</option>
                {keeperOptions.map(k => <option key={k} value={k}>{k}</option>)}
              </select>
            </label>
            <label>
              <span className="field-label">搜索模块名</span>
              <input value={q} onChange={e => setQ(e.target.value)} placeholder="输入关键词快速过滤" />
            </label>
          </div>

          <div className="transfer-toolbar">
            <span className="muted">已选 <b>{selected.length}</b> / {modules.length} 个模块</span>
            <div className="row-actions">
              <button type="button" className="icon-btn" onClick={selectAllFiltered}>全选当前筛选</button>
              <button type="button" className="icon-btn" onClick={() => setSelected([])}>清空</button>
            </div>
          </div>

          <div className="transfer-list">
            {loading && <div className="muted" style={{ padding: 14, textAlign: 'center' }}>加载模块中…</div>}
            {!loading && filtered.length === 0 && <div className="muted" style={{ padding: 14, textAlign: 'center' }}>无匹配模块</div>}
            {!loading && filtered.map(m => (
              <label key={m.id} className={`transfer-item${selected.includes(m.name) ? ' on' : ''}`}>
                <input type="checkbox" checked={selected.includes(m.name)} onChange={() => toggle(m.name)} />
                <span className="transfer-item-name">{m.name}</span>
                <span className="badge">{m.keeper || '待指定'}</span>
              </label>
            ))}
          </div>

          <label style={{ marginTop: 12 }}>
            <span className="field-label">转交给目标维护人 <span className="req">*</span></span>
            <input
              list="transfer-target-keepers"
              value={targetKeeper}
              onChange={e => setTargetKeeper(e.target.value)}
              placeholder="选择团队成员姓名或直接输入"
              maxLength={40}
            />
            <datalist id="transfer-target-keepers">
              {targetOptions.map(name => <option key={name} value={name} />)}
            </datalist>
          </label>

          {error && <p className="form-error">{error}</p>}
          <div className="modal-actions">
            <button type="button" className="btn secondary" onClick={onClose} disabled={busy}>取消</button>
            <button type="submit" className="btn" disabled={busy || !selected.length}>
              {busy ? '转交中…' : `确认转交（${selected.length}）`}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}

export default function UserManageView({ currentUser, source = '', onUserUpdated }) {
  const [data, setData] = useState({ items: [], unlinked_keepers: [], unassigned_count: 0 })
  const [loading, setLoading] = useState(true)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [createOpen, setCreateOpen] = useState(false)
  const [createForm, setCreateForm] = useState({ username: '', display_name: '', role: 'member', password: '' })
  const [createBusy, setCreateBusy] = useState(false)
  const [createError, setCreateError] = useState('')
  const [editing, setEditing] = useState(null)
  const [editForm, setEditForm] = useState({ display_name: '', role: 'member', is_active: true, sync_modules: true })
  const [editBusy, setEditBusy] = useState(false)
  const [editError, setEditError] = useState('')
  const [pwResult, setPwResult] = useState(null)
  const [transferOpen, setTransferOpen] = useState(false)
  const [actionBusyId, setActionBusyId] = useState(null)

  const fetchUsers = useCallback(async () => {
    const r = await apiFetch(`/api/admin/users?source=${encodeURIComponent(source)}`, { cache: 'no-store' })
    const d = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(extractErrorMessage(d, `加载失败（${r.status}）`))
    return d
  }, [source])

  const load = useCallback(async () => {
    setError('')
    try {
      const d = await fetchUsers()
      setData(d)
    } catch (err) {
      setError(err.message || '加载用户列表失败')
    } finally {
      setLoading(false)
    }
  }, [fetchUsers])

  useEffect(() => {
    let active = true
    fetchUsers()
      .then(d => {
        if (!active) return
        setError('')
        setData(d)
      })
      .catch(err => {
        if (active) setError(err.message || '加载用户列表失败')
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [fetchUsers])

  const openCreate = (presetName = '') => {
    setCreateForm({ username: '', display_name: presetName, role: 'member', password: '' })
    setCreateError('')
    setCreateOpen(true)
  }

  const submitCreate = async e => {
    e.preventDefault()
    if (!createForm.username.trim()) { setCreateError('请填写登录账号'); return }
    if (!createForm.display_name.trim()) { setCreateError('请填写展示姓名'); return }
    setCreateBusy(true); setCreateError(''); setNotice('')
    try {
      const r = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          username: createForm.username.trim(),
          display_name: createForm.display_name.trim(),
          role: createForm.role,
          password: createForm.password.trim(),
        }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(d, `创建失败（${r.status}）`))
      setCreateOpen(false)
      setPwResult({
        title: '成员账号已开通',
        username: d.user.username,
        display_name: d.user.display_name,
        password: d.initial_password,
      })
      setNotice(`已开通成员「${d.user.display_name}」（${d.user.username}）`)
      await load()
    } catch (err) {
      setCreateError(err.message || '创建成员失败')
    } finally {
      setCreateBusy(false)
    }
  }

  const openEdit = u => {
    setEditing(u)
    setEditForm({
      display_name: u.display_name,
      role: u.role,
      is_active: Boolean(u.is_active),
      sync_modules: true,
    })
    setEditError('')
  }

  const submitEdit = async e => {
    e.preventDefault()
    if (!editing) return
    if (!editForm.display_name.trim()) { setEditError('请填写展示姓名'); return }
    setEditBusy(true); setEditError(''); setNotice('')
    try {
      const r = await apiFetch(`/api/admin/users/${editing.id}?source=${encodeURIComponent(source)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          display_name: editForm.display_name.trim(),
          role: editForm.role,
          is_active: editForm.is_active,
          sync_modules: editForm.sync_modules,
        }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(d, `保存失败（${r.status}）`))
      const syncedNote = d.synced_modules ? `，已同步更新 ${d.synced_modules} 个模块的维护人` : ''
      setNotice(`已更新成员「${d.user.display_name}」信息${syncedNote}`)
      if (d.user.id === currentUser?.id) onUserUpdated?.(d.user)
      setEditing(null)
      await load()
    } catch (err) {
      setEditError(err.message || '更新成员失败')
    } finally {
      setEditBusy(false)
    }
  }

  const toggleActive = async u => {
    const next = !u.is_active
    const verb = next ? '启用' : '停用'
    if (!next && !window.confirm(`确定停用「${u.display_name}」（${u.username}）吗？\n停用后该成员会立即下线，无法再登录。`)) return
    setActionBusyId(u.id); setNotice(''); setError('')
    try {
      const r = await apiFetch(`/api/admin/users/${u.id}?source=${encodeURIComponent(source)}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ is_active: next }),
      })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(d, `${verb}失败（${r.status}）`))
      setNotice(`已${verb}成员「${u.display_name}」`)
      await load()
    } catch (err) {
      setError(err.message || `${verb}失败`)
    } finally {
      setActionBusyId(null)
    }
  }

  const resetPassword = async u => {
    if (!window.confirm(`确定重置「${u.display_name}」（${u.username}）的密码吗？\n重置后系统会生成新的随机密码并强制该成员重新登录改密。`)) return
    setActionBusyId(u.id); setNotice(''); setError('')
    try {
      const r = await apiFetch(`/api/admin/users/${u.id}/reset-password`, { method: 'POST' })
      const d = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(extractErrorMessage(d, `重置失败（${r.status}）`))
      setPwResult({
        title: '密码已重置',
        username: d.user.username,
        display_name: d.user.display_name,
        password: d.initial_password,
      })
      setNotice(`已重置「${u.display_name}」的密码`)
      await load()
    } catch (err) {
      setError(err.message || '重置密码失败')
    } finally {
      setActionBusyId(null)
    }
  }

  const activeCount = data.items.filter(u => u.is_active).length
  const adminCount = data.items.filter(u => u.is_active && u.role === 'admin').length

  return (
    <div>
      <div className="card glass-top">
        <div className="library-head">
          <div className="source-banner">
            <b>团队成员与权限管理</b>
            <span className="muted">展示姓名与模块库维护人一致时，成员自动获得对应模块的维护权限</span>
          </div>
          <div className="row-actions">
            <button type="button" className="btn secondary add-module-btn" onClick={() => setTransferOpen(true)}>
              ⇄ 批量转交模块
            </button>
            <button type="button" className="btn add-module-btn" onClick={() => openCreate('')}>
              ＋ 新建成员
            </button>
          </div>
        </div>
        {notice && <div className="success-note library-notice">✓ {notice}</div>}
        {error && <p className="form-error">{error}</p>}
        <div className="stats">
          <span>成员总数 <b>{data.items.length}</b></span>
          <span>启用中 <b>{activeCount}</b></span>
          <span>超级管理员 <b>{adminCount}</b></span>
          <span>待关联维护人 <b>{data.unlinked_keepers.length}</b></span>
          {data.unassigned_count > 0 && <span>未指定模块 <b>{data.unassigned_count}</b></span>}
        </div>
      </div>

      {data.unlinked_keepers.length > 0 && (
        <div className="card glass-top unlinked-banner">
          <div className="unlinked-head">
            <div>
              <b>发现尚未开通账号的模块维护人（{data.unlinked_keepers.length}）</b>
              <p className="muted">点击下方按钮可直接按维护人姓名预填创建账号，创建后即自动关联名下模块。</p>
            </div>
          </div>
          <div className="unlinked-chips">
            {data.unlinked_keepers.map(k => (
              <div key={k.name} className="unlinked-chip">
                <span><b>{k.name}</b> · {k.module_count} 个模块</span>
                <button type="button" className="icon-btn" onClick={() => openCreate(k.name)}>＋ 开通账号</button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card glass-top" style={{ padding: 0 }}>
        <table>
          <thead>
            <tr>
              <th>成员</th>
              <th>角色</th>
              <th>状态</th>
              <th>名下模块</th>
              <th>最近登录</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr><td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 20 }}>加载中…</td></tr>
            )}
            {!loading && data.items.map(u => (
              <tr key={u.id}>
                <td>
                  <div className="user-cell">
                    <span className={`user-avatar${u.role === 'admin' ? ' admin' : ''}`}>{initials(u.display_name)}</span>
                    <div>
                      <div className="user-cell-name">
                        <b>{u.display_name}</b>
                        {u.id === currentUser?.id && <span className="mine-badge">当前账号</span>}
                      </div>
                      <div className="user-cell-sub">@{u.username}</div>
                    </div>
                  </div>
                </td>
                <td>
                  <span className={`role-pill ${u.role === 'admin' ? 'role-admin' : 'role-member'}`}>
                    {u.role === 'admin' ? '超级管理员' : '团队成员'}
                  </span>
                </td>
                <td>
                  <div className="status-cell">
                    <span className={`status-pill ${u.is_active ? 'on' : 'off'}`}>
                      {u.is_active ? '启用中' : '已停用'}
                    </span>
                    {u.must_change_password && <span className="pending-pw-tag">待改密</span>}
                  </div>
                </td>
                <td><b>{u.module_count}</b> 个</td>
                <td className="muted">{u.last_login_at || '从未登录'}</td>
                <td>
                  <div className="row-actions">
                    <button type="button" className="icon-btn" disabled={actionBusyId === u.id} onClick={() => openEdit(u)}>编辑</button>
                    <button type="button" className="icon-btn" disabled={actionBusyId === u.id} onClick={() => resetPassword(u)}>重置密码</button>
                    <button
                      type="button"
                      className={`icon-btn${u.is_active ? ' danger' : ''}`}
                      disabled={actionBusyId === u.id}
                      onClick={() => toggleActive(u)}
                    >
                      {u.is_active ? '停用' : '启用'}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {!loading && data.items.length === 0 && (
              <tr><td colSpan={6} className="muted" style={{ textAlign: 'center', padding: 20 }}>暂无成员</td></tr>
            )}
          </tbody>
        </table>
      </div>

      {createOpen && (
        <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !createBusy) setCreateOpen(false) }}>
          <div className="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="create-user-title">
            <div className="modal-head">
              <div>
                <h3 id="create-user-title">新建团队成员</h3>
                <p>展示姓名与模块维护人一致时自动关联对应模块</p>
              </div>
              <button type="button" className="modal-close" onClick={() => !createBusy && setCreateOpen(false)} aria-label="关闭">×</button>
            </div>
            <form className="add-module-form" onSubmit={submitCreate}>
              <div className="form-grid-2">
                <label>
                  <span className="field-label">登录账号 <span className="req">*</span></span>
                  <input
                    autoFocus
                    value={createForm.username}
                    onChange={e => setCreateForm({ ...createForm, username: e.target.value })}
                    placeholder="小写字母/数字/下划线，如 zhoushuai"
                    maxLength={32}
                  />
                </label>
                <label>
                  <span className="field-label">展示姓名 <span className="req">*</span></span>
                  <input
                    value={createForm.display_name}
                    onChange={e => setCreateForm({ ...createForm, display_name: e.target.value })}
                    placeholder="与模块维护人一致，如 周帅"
                    maxLength={32}
                  />
                </label>
              </div>
              <div className="form-grid-2">
                <label>
                  <span className="field-label">角色</span>
                  <select value={createForm.role} onChange={e => setCreateForm({ ...createForm, role: e.target.value })}>
                    <option value="member">团队成员</option>
                    <option value="admin">超级管理员</option>
                  </select>
                </label>
                <label>
                  <span className="field-label">初始密码 <span className="optional">留空自动生成</span></span>
                  <input
                    value={createForm.password}
                    onChange={e => setCreateForm({ ...createForm, password: e.target.value })}
                    placeholder="留空生成 12 位随机强密码"
                  />
                </label>
              </div>
              {createError && <p className="form-error">{createError}</p>}
              <div className="modal-actions">
                <button type="button" className="btn secondary" onClick={() => setCreateOpen(false)} disabled={createBusy}>取消</button>
                <button type="submit" className="btn" disabled={createBusy}>{createBusy ? '创建中…' : '确认创建'}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {editing && (
        <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget && !editBusy) setEditing(null) }}>
          <div className="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="edit-user-title">
            <div className="modal-head">
              <div>
                <h3 id="edit-user-title">编辑成员：@{editing.username}</h3>
                <p>修改姓名、角色或启用状态</p>
              </div>
              <button type="button" className="modal-close" onClick={() => !editBusy && setEditing(null)} aria-label="关闭">×</button>
            </div>
            <form className="add-module-form" onSubmit={submitEdit}>
              <div className="form-grid-2">
                <label>
                  <span className="field-label">展示姓名 <span className="req">*</span></span>
                  <input
                    autoFocus
                    value={editForm.display_name}
                    onChange={e => setEditForm({ ...editForm, display_name: e.target.value })}
                    maxLength={32}
                  />
                </label>
                <label>
                  <span className="field-label">角色</span>
                  <select value={editForm.role} onChange={e => setEditForm({ ...editForm, role: e.target.value })}>
                    <option value="member">团队成员</option>
                    <option value="admin">超级管理员</option>
                  </select>
                </label>
              </div>
              <label className="inline-check">
                <input
                  type="checkbox"
                  checked={editForm.is_active}
                  onChange={e => setEditForm({ ...editForm, is_active: e.target.checked })}
                />
                <span>启用该账号（取消勾选将立即踢出当前登录会话）</span>
              </label>
              {editForm.display_name.trim() !== editing.display_name && (
                <label className="inline-check">
                  <input
                    type="checkbox"
                    checked={editForm.sync_modules}
                    onChange={e => setEditForm({ ...editForm, sync_modules: e.target.checked })}
                  />
                  <span>同步将名下模块的维护人更新为「{editForm.display_name.trim() || '新姓名'}」</span>
                </label>
              )}
              {editError && <p className="form-error">{editError}</p>}
              <div className="modal-actions">
                <button type="button" className="btn secondary" onClick={() => setEditing(null)} disabled={editBusy}>取消</button>
                <button type="submit" className="btn" disabled={editBusy}>{editBusy ? '保存中…' : '保存修改'}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {pwResult && <PasswordResultModal info={pwResult} onClose={() => setPwResult(null)} />}

      {transferOpen && (
        <TransferModulesModal
          source={source}
          users={data.items}
          onClose={() => setTransferOpen(false)}
          onTransferred={async res => {
            setTransferOpen(false)
            setNotice(`已将 ${res.count} 个模块转交给「${res.target_keeper}」`)
            await load()
          }}
        />
      )}
    </div>
  )
}
