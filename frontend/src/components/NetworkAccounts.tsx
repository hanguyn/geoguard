import { useEffect, useState } from 'react'
import type { AxiosInstance } from 'axios'
import { networkError } from '../networkApi'
import type { AuditRecord, Role, User } from '../networkTypes'

export function NetworkAccounts({ api, current, active }: { api: AxiosInstance; current: User; active: boolean }) {
  const [users, setUsers] = useState<User[]>([])
  const [audit, setAudit] = useState<AuditRecord[]>([])
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<Role>('viewer')
  const [error, setError] = useState('')
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!active || current.role !== 'admin') return
    const controller = new AbortController()
    Promise.all([
      api.get<User[]>('/auth/users', { signal: controller.signal }),
      api.get<AuditRecord[]>('/auth/audit?limit=50', { signal: controller.signal }),
    ]).then(([u, a]) => {
      if (!controller.signal.aborted) { setUsers(u.data); setAudit(a.data); setError('') }
    }).catch((failure) => { if (!controller.signal.aborted) setError(networkError(failure)) })
    return () => controller.abort()
  }, [active, api, current.role, revision])

  async function mutate(run: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try { await run(); setRevision((value) => value + 1) } catch (failure) { setError(networkError(failure)) }
    finally { setBusy(false) }
  }

  if (current.role !== 'admin') return <section className="net-card"><h3>Quyền tài khoản</h3><p>Chỉ quản trị viên được quản lý người dùng và xem nhật ký bảo mật.</p></section>
  return <div className="network-grid">
    <section className="net-card">
      <h3>Quản lý tài khoản</h3>
      <form onSubmit={(event) => { event.preventDefault(); void mutate(async () => {
        await api.post('/auth/users', { username, password, role }); setUsername(''); setPassword('')
      }) }}>
        <label>Tên đăng nhập<input required minLength={3} maxLength={40} value={username} onChange={(event) => setUsername(event.target.value)} /></label>
        <label>Mật khẩu mới<input type="password" autoComplete="new-password" required minLength={15} maxLength={256}
          value={password} onChange={(event) => setPassword(event.target.value)} /></label>
        <label>Vai trò<select value={role} onChange={(event) => setRole(event.target.value as Role)}>
          <option value="viewer">Viewer · chỉ xem</option><option value="operator">Operator · thực thi phiên</option><option value="admin">Admin · quản trị</option>
        </select></label>
        <button className="net-button primary" disabled={busy}>Tạo tài khoản</button>
      </form>
      <div className="net-user-list">{users.map((user) => <div key={user.id} className="net-user">
        <div><strong>{user.username}</strong> <span>{user.active === false ? 'Ngừng hoạt động' : 'Hoạt động'}</span></div>
        <select aria-label={`Vai trò ${user.username}`} disabled={busy || user.id === current.id} value={user.role}
          onChange={(event) => void mutate(() => api.patch(`/auth/users/${user.id}`, { role: event.target.value }))}>
          <option value="viewer">Viewer</option><option value="operator">Operator</option><option value="admin">Admin</option>
        </select>
        <button className="net-button secondary" type="button" disabled={busy || user.id === current.id}
          onClick={() => void mutate(() => api.patch(`/auth/users/${user.id}`, { active: user.active === false }))}>
          {user.active === false ? 'Kích hoạt' : 'Vô hiệu hóa'}
        </button>
      </div>)}</div>
    </section>
    <section className="net-card">
      <div className="net-section-head"><h3>Nhật ký quản trị và kết nối</h3>
        <button className="net-button secondary" type="button" onClick={() => setRevision((value) => value + 1)}>Tải lại</button>
      </div>
      {!audit.length && <p className="net-hint">Chưa có sự kiện.</p>}
      <div className="net-table-wrap"><table className="net-table">
        <thead><tr><th>Thời gian</th><th>Người dùng</th><th>Hành động</th><th>Kết quả</th></tr></thead>
        <tbody>{audit.map((item) => <tr key={item.id}><td>{new Date(item.created_at).toLocaleString('vi-VN')}</td>
          <td>{item.actor_username ?? 'Hệ thống'}</td><td>{item.action}{item.subject ? ` · ${item.subject}` : ''}</td><td>{item.outcome}</td></tr>)}</tbody>
      </table></div>
    </section>
    {error && <p role="alert" className="net-error">{error}</p>}
  </div>
}
