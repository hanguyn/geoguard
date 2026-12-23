import { useState } from 'react'
import { LockKeyhole, ShieldCheck } from 'lucide-react'
import type { AxiosInstance } from 'axios'
import type { AuthResponse } from '../networkTypes'
import { networkError } from '../networkApi'

export function NetworkAuth({ api, configured, onAuthenticated }: {
  api: AxiosInstance
  configured: boolean | null
  onAuthenticated: (data: AuthResponse) => void
}) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function authenticate(event: React.FormEvent) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      const { data } = await api.post<AuthResponse>(configured ? '/auth/login' : '/auth/bootstrap', { username, password })
      setPassword('')
      onAuthenticated(data)
    } catch (failure) { setError(networkError(failure)) }
    finally { setPending(false) }
  }

  return <div className="net-auth-card net-card">
    <div className="net-auth-icon"><ShieldCheck /></div>
    <h2>{configured === null ? 'Đang kiểm tra tài khoản…' : configured ? 'Đăng nhập Control Plane' : 'Thiết lập quản trị viên'}</h2>
    <p>{configured ? 'Đăng nhập để quản lý gateway, VPN và nhật ký bảo mật.'
      : 'Tạo tài khoản quản trị đầu tiên cho lab. Bạn tự chọn mật khẩu và giữ thông tin này.'}</p>
    {configured !== null && <form onSubmit={authenticate}>
      <label>Tên đăng nhập<input required minLength={3} maxLength={40} autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} /></label>
      <label>Mật khẩu<input required type="password" minLength={configured ? 1 : 15} maxLength={256}
        autoComplete={configured ? 'current-password' : 'new-password'} value={password} onChange={(event) => setPassword(event.target.value)} /></label>
      {!configured && <p className="net-hint">Mật khẩu ít nhất 15 ký tự. Tên đăng nhập có thể dùng chữ, số, dấu chấm, gạch ngang và gạch dưới.</p>}
      <button className="net-button primary" disabled={pending}><LockKeyhole />{pending ? 'Đang xác thực…' : configured ? 'Đăng nhập' : 'Tạo quản trị viên'}</button>
    </form>}
    {error && <p className="net-error" role="alert">{error}</p>}
  </div>
}
