import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { Activity, ArrowLeft, ChartNoAxesCombined, Globe2, Lock, LogOut, Network, Router, ShieldCheck, Users, Wifi } from 'lucide-react'
import type { Coordinates } from '../types'
import type { AuthResponse, AuthStatus, Gateway, Metrics, MonitoringSample, NetworkState, RecoveryStatus, Recommendation, SecurityReport, SessionRecord, User, Weights } from '../networkTypes'
import { networkClient, networkError } from '../networkApi'
import { REGIONS } from '../networkRegions'
import { NetworkAuth } from './NetworkAuth'
import { NetworkAccounts } from './NetworkAccounts'
import { NetworkGatewayManager } from './NetworkGatewayManager'
import { NetworkLocationTools } from './NetworkLocationTools'
import { NetworkMap } from './NetworkMap'
import './network.css'

const navigation = [
  { id: 'overview', label: 'Overview', Icon: Activity },
  { id: 'location', label: 'Location', Icon: Globe2 },
  { id: 'vpn', label: 'VPN', Icon: Wifi },
  { id: 'gateways', label: 'Gateways', Icon: Router },
  { id: 'security', label: 'Security', Icon: Lock },
  { id: 'monitoring', label: 'Monitoring', Icon: ChartNoAxesCombined },
  { id: 'accounts', label: 'Accounts', Icon: Users },
] as const
type Tab = (typeof navigation)[number]['id']
const stateLabels = { disconnected: 'Đã ngắt', connecting: 'Đang kết nối', connected: 'Đã kết nối', error: 'Lỗi kết nối', unavailable: 'Agent không khả dụng' }
const defaultWeights: Weights = { latency: 0.35, packet_loss: 0.30, load: 0.20, bandwidth: 0.15 }
const weightsLabels = { latency: 'Độ trễ', packet_loss: 'Mất gói', load: 'Tải Gateway', bandwidth: 'Băng thông' }
const evidenceLabels: Record<string, string> = { route: 'Định tuyến', ipv6: 'IPv6', dns: 'DNS', public_ip: 'Public IP đầu ra', kill_switch: 'Kill switch', handshake: 'WireGuard handshake', webrtc: 'WebRTC', location: 'Vị trí đầu ra' }

function fmt(value?: number | null, unit = '') {
  return value == null || !Number.isFinite(value) ? '—' : `${new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 }).format(value)}${unit}`
}
function dateTime(value?: string | null) {
  return value ? new Date(value).toLocaleString('vi-VN') : '—'
}
function bytes(value?: number | null) { return value == null ? '—' : value < 1024 ? `${value} B` : value < 1024 * 1024 ? fmt(value / 1024, ' KiB') : fmt(value / 1024 / 1024, ' MiB') }

export function NetworkConsole({ onBack }: { onBack: () => void }) {
  const [tab, setTab] = useState<Tab>('overview')
  const [token, setToken] = useState<string | null>(null)
  const currentToken = useRef<string | null>(null)
  const [user, setUser] = useState<User | null>(null)
  const [configured, setConfigured] = useState<boolean | null>(null)
  const [authError, setAuthError] = useState('')
  const api = useMemo(() => networkClient(token), [token])
  const [gateways, setGateways] = useState<Gateway[]>([])
  const [status, setStatus] = useState<NetworkState | null>(null)
  const [region, setRegion] = useState('LAB')
  const [weights, setWeights] = useState(defaultWeights)
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null)
  const [verification, setVerification] = useState<SecurityReport | null>(null)
  const [recovery, setRecovery] = useState<RecoveryStatus | null>(null)
  const [previousPublicIP, setPreviousPublicIP] = useState<string | null>(null)
  const [currentPublicIP, setCurrentPublicIP] = useState<string | null>(null)
  const [showPublicIP, setShowPublicIP] = useState(false)
  const [sessions, setSessions] = useState<SessionRecord[]>([])
  const [metricsHistory, setMetricsHistory] = useState<Metrics[]>([])
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const [inspected, setInspected] = useState<Coordinates | null>(null)
  const [focus, setFocus] = useState<Coordinates | null>(null)
  const [picked, setPicked] = useState<Coordinates | null>(null)

  const clearSession = useCallback(() => {
    currentToken.current = null
    setToken(null); setUser(null); setStatus(null); setGateways([]); setSessions([])
    setRecommendation(null); setVerification(null); setRecovery(null); setMetricsHistory([])
    setCurrentPublicIP(null); setPreviousPublicIP(null); setShowPublicIP(false)
    setInspected(null); setFocus(null); setPicked(null); setError(''); setPollError(''); setBusy('')
    setRegion('LAB'); setWeights(defaultWeights); setTab('overview')
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    api.get<AuthStatus>('/auth/status', { signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) { setConfigured(data.configured); setAuthError('') }
    }).catch((failure) => { if (!controller.signal.aborted) setAuthError(networkError(failure)) })
    return () => controller.abort()
  }, [api])

  useEffect(() => {
    if (!user || !token) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const [s, g, h, r, m] = await Promise.all([
          api.get<NetworkState>('/status', { signal: controller.signal }),
          api.get<Gateway[]>('/gateways', { signal: controller.signal }),
          api.get<SessionRecord[]>('/sessions', { signal: controller.signal }),
          api.get<RecoveryStatus>('/recovery', { signal: controller.signal }),
          api.get<MonitoringSample[]>('/monitoring/history', { signal: controller.signal }),
        ])
        if (controller.signal.aborted || currentToken.current !== token) return
        setStatus(s.data); setGateways(g.data); setSessions(h.data); setRecovery(r.data); setPollError('')
        setMetricsHistory(m.data.slice(0, 20).reverse().map((item) => ({ ...item.metrics, monitored_at: item.observed_at })))
      } catch (failure) {
        if (!controller.signal.aborted && currentToken.current === token) {
          if (isAxiosError(failure) && failure.response?.status === 401) clearSession()
          else setPollError(networkError(failure))
        }
      } finally {
        if (!controller.signal.aborted && currentToken.current === token) timer = setTimeout(poll, 5000)
      }
    }
    void poll()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [api, user, token, revision, clearSession])

  function authenticate(data: AuthResponse) {
    currentToken.current = data.token
    setToken(data.token); setUser(data.user); setConfigured(true)
  }

  async function logout() {
    clearSession()
    try { await api.post('/auth/logout') } catch { /* the local session is already cleared */ }
  }

  function chooseRegion(id: string) {
    if (busy || currentToken.current !== token) return
    setRegion(id); setRecommendation(null)
    const entry = REGIONS.find((item) => item.id === id)
    if (entry?.point) setFocus(entry.point)
  }

  async function perform(name: string, run: (isCurrent: () => boolean) => Promise<void>) {
    const isCurrent = () => Boolean(token) && currentToken.current === token
    if (busy || !isCurrent()) return
    setBusy(name); setError('')
    try {
      await run(isCurrent)
    } catch (failure) {
      if (isCurrent()) {
        if (isAxiosError(failure) && failure.response?.status === 401) clearSession()
        else setError(networkError(failure))
      }
    } finally {
      if (isCurrent()) setBusy('')
    }
  }

  async function recommend() {
    await perform('recommend', async (isCurrent) => {
      const { data } = await api.post<Recommendation>('/routing/recommend', { region, weights })
      if (!isCurrent()) return
      setRecommendation(data)
    })
  }

  async function connect(operation: 'connect' | 'reconnect') {
    if (!recommendation?.selected_gateway_id) return
    await perform(operation, async (isCurrent) => {
      const { data } = await api.post<NetworkState>(`/${operation}`, { gateway_id: recommendation.selected_gateway_id })
      if (!isCurrent()) return
      setStatus(data); setVerification(null); setRevision((value) => value + 1)
    })
  }

  async function disconnect() {
    await perform('disconnect', async (isCurrent) => {
      const { data } = await api.post<NetworkState>('/disconnect')
      if (!isCurrent()) return
      setStatus(data); setVerification(null); setRevision((value) => value + 1)
    })
  }

  async function verify(publicIP: boolean) {
    await perform('verify', async (isCurrent) => {
      const { data } = await api.get<SecurityReport>('/security/verify', { params: { public_ip: publicIP } })
      if (!isCurrent()) return
      setVerification(data)
      const address = data.checks.public_ip?.address
      if (typeof address === 'string') {
        setPreviousPublicIP(currentPublicIP); setCurrentPublicIP(address); setShowPublicIP(false)
      }
    })
  }

  async function updateRecovery(enabled: boolean) {
    await perform('recovery', async (isCurrent) => {
      const { data } = await api.post<RecoveryStatus>('/recovery', { enabled })
      if (!isCurrent()) return
      setRecovery(data)
      setRevision((value) => value + 1)
    })
  }

  const canOperate = user?.role === 'admin' || user?.role === 'operator'
  const lab = status?.configured_gateway_ids.includes('lab-01') ?? false
  const state = status?.state ?? 'unavailable'
  const metric = status?.metrics
  const egress = verification?.checks.public_ip
  const egressPoint = egress?.status === 'observed' && typeof egress.latitude === 'number' && typeof egress.longitude === 'number'
    && Number.isFinite(egress.latitude) && Number.isFinite(egress.longitude) && Math.abs(egress.latitude) <= 90 && Math.abs(egress.longitude) <= 180
    ? { latitude: egress.latitude, longitude: egress.longitude } : null
  const regionOptions = [...REGIONS.map(({ id, name }) => ({ id, name })), ...Array.from(
    new Set(gateways.map((gateway) => gateway.region).filter((id) => !REGIONS.some((item) => item.id === id) && id !== region)),
  ).map((id) => ({ id, name: id }))]
  if (region && !regionOptions.some((item) => item.id === region)) regionOptions.push({ id: region, name: region })

  const connectionCard = <section className="net-card net-connection">
    <div className="net-section-head"><h3>Trạng thái WireGuard</h3><span className={`net-chip ${state}`}>{stateLabels[state]}</span></div>
    <div className="net-connection-main"><div className={`net-state-icon ${state}`}><ShieldCheck /></div>
      <div><strong>{status?.gateway_id ?? 'Chưa có Gateway đang kết nối'}</strong><p>Data Plane · {lab ? 'Lab Docker riêng' : 'Chờ agent'}</p></div></div>
    <dl className="net-details compact">
      <div><dt>Handshake</dt><dd>{dateTime(status?.handshake_at)}</dd></div>
      <div><dt>RX / TX</dt><dd>{bytes(status?.rx_bytes)} / {bytes(status?.tx_bytes)}</dd></div>
      <div><dt>Agent</dt><dd>{status?.available ? 'Có phản hồi' : 'Không khả dụng'}</dd></div>
    </dl>
    {status?.reason && <p className="net-hint">{status.reason}</p>}
    <button className="net-button danger" type="button" disabled={!canOperate || Boolean(busy) || !status?.available || state === 'disconnected'}
      onClick={() => void disconnect()}>Ngắt phiên</button>
    <label className="net-recovery-toggle">
      <input type="checkbox" checked={recovery?.enabled === true} disabled={!canOperate || Boolean(busy) || !recovery?.available}
        onChange={(event) => void updateRecovery(event.target.checked)} />
      Tự động khôi phục kết nối
    </label>
    <p className="net-hint">Thử lại cùng gateway khi phép đo cho thấy mạng phục hồi. Số lần thử: {recovery?.attempts ?? '—'}.</p>
  </section>

  const routingCard = <section className="net-card">
    <div className="net-section-head"><h3>Chọn Gateway phù hợp</h3><Router /></div>
    <label>Khu vực muốn truy cập<select value={region} disabled={Boolean(busy)} onChange={(event) => chooseRegion(event.target.value)}>
      {regionOptions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    <details className="net-weights"><summary>Trọng số Routing Engine</summary>
      <div className="net-inline net-weights-grid">{(Object.keys(weights) as Array<keyof Weights>).map((key) =>
        <label key={key}>{weightsLabels[key]}
          <input type="number" min="0" max="1" step=".05" value={weights[key]} disabled={Boolean(busy)}
            onChange={(event) => { setWeights({ ...weights, [key]: Number(event.target.value) }); setRecommendation(null) }} />
        </label>)}</div>
      <p className="net-hint">Điểm nhỏ hơn được ưu tiên. Thiếu số liệu được hiển thị và tính chi phí bảo thủ.</p>
    </details>
    <div className="net-actions">
      <button className="net-button secondary" disabled={Boolean(busy) || Object.values(weights).some((value) => value < 0 || value > 1) || !Object.values(weights).some((value) => value > 0)}
        onClick={() => void recommend()}>Tìm Gateway</button>
      <button className="net-button primary" disabled={!canOperate || Boolean(busy) || !recommendation?.selected_gateway_id || state === 'connected'}
        onClick={() => void connect('connect')}>Kết nối</button>
      <button className="net-button secondary" disabled={!canOperate || Boolean(busy) || !recommendation?.selected_gateway_id || state === 'disconnected'}
        onClick={() => void connect('reconnect')}>Kết nối lại</button>
    </div>
    {recommendation && <div className="net-recommendation">
      <strong>{recommendation.selected_gateway_id ? `Đề xuất: ${recommendation.selected_gateway_id}` : 'Chưa có Gateway đủ điều kiện tại vùng này'}</strong>
      {recommendation.candidates.map((item) => <div className="net-candidate" key={item.gateway_id}>
        <span>{item.label}<small>{item.reason}</small></span>
        <b>{item.score === null ? '—' : fmt(item.score)}</b>
      </div>)}
    </div>}
  </section>

  return <div className="network-console">
    <header className="net-header">
      <div className="net-brand"><ShieldCheck /><div><strong>GeoGuard</strong><small>Network Control Plane</small></div></div>
      <button className="net-button secondary" onClick={onBack}><ArrowLeft />Định vị &amp; Điểm danh</button>
      {user && <div className="net-account"><span>{user.username} · {user.role}</span><button className="net-button secondary" onClick={() => void logout()}><LogOut />Đăng xuất</button></div>}
    </header>
    {!user ? <div className="net-auth-layout"><NetworkAuth api={api} configured={configured} onAuthenticated={authenticate} />
      {authError && <p className="net-error" role="alert">{authError}</p>}</div> : <>
      <nav className="net-nav" aria-label="Network modules">
        {navigation.map(({ id, label, Icon }) => <button type="button" key={id} aria-current={tab === id ? 'page' : undefined}
          onClick={() => setTab(id)}><Icon />{label}</button>)}
      </nav>
      <main className="net-main">
        <div className="net-title"><div><h1>{navigation.find((item) => item.id === tab)?.label}</h1>
          <p>{tab === 'overview' ? 'Quản lý kết nối WireGuard, lựa chọn Gateway và kiểm chứng Data Plane.' : 'GeoGuard Network Lab'}</p></div>
          <span className="net-chip lab">Lab Docker · hạ tầng cục bộ</span></div>
        {busy && <p className="net-hint" role="status">Đang thực hiện thao tác…</p>}
        {pollError && <p className="net-error" role="alert">{pollError}</p>}
        {error && <p className="net-error" role="alert">{error}</p>}
        {(tab === 'overview' || tab === 'location' || tab === 'gateways') &&
          <NetworkMap gateways={gateways} region={region} onRegion={chooseRegion} inspected={inspected} egress={egressPoint} focus={focus}
            onPoint={tab === 'location' ? setPicked : undefined} />}
        {tab === 'overview' && <div className="network-grid">{connectionCard}{routingCard}</div>}
        {tab === 'location' && <NetworkLocationTools api={api} pickedPoint={picked}
          onInspect={(point) => { if (currentToken.current === token) { setInspected(point); setFocus(point) } }}
          onPlace={(point, country) => { if (currentToken.current === token) { if (country) chooseRegion(country.toUpperCase()); setFocus(point) } }} />}
        {tab === 'vpn' && <div className="network-grid">{connectionCard}{routingCard}
          <section className="net-card"><h3>Luồng truyền tải</h3><div className="net-flow"><span>Client Agent</span><ArrowLeft className="flow-arrow" /><span>WireGuard Gateway</span><ArrowLeft className="flow-arrow" /><span>Internet</span></div>
            <p>Control Plane dùng API riêng. Tunnel và firewall thực thi bên trong mạng Docker lab; ứng dụng Windows tiếp tục dùng kết nối thông thường.</p></section></div>}
        {tab === 'gateways' && <NetworkGatewayManager api={api} gateways={gateways} role={user.role} onChange={() => setRevision((value) => value + 1)} />}
        {tab === 'security' && <div className="network-grid">
          <section className="net-card security-card"><div className="net-section-head"><h3>Xác minh Data Plane</h3><Lock /></div>
            <div className="net-actions"><button className="net-button primary" disabled={!canOperate || Boolean(busy) || !status?.available} onClick={() => void verify(false)}>Kiểm tra cấu hình &amp; tuyến</button>
              <button className="net-button secondary" disabled={!canOperate || Boolean(busy) || !status?.available} onClick={() => void verify(true)}>Xác minh thêm Public IP</button></div>
            <p className="net-hint">Kết quả dựa trên bằng chứng từ agent. Truy vấn IP đầu ra diễn ra khi bạn bấm kiểm tra.</p>
            {verification && <div className="net-evidence">
              <p>Kiểm tra lúc {dateTime(verification.checked_at)}</p>
              {verification.reason && <p>{verification.reason}</p>}
              {currentPublicIP && previousPublicIP && <p className="net-hint">{currentPublicIP === previousPublicIP ? 'IP đầu ra chưa thay đổi so với lần đo trước.' : 'IP đầu ra đã thay đổi so với lần đo trước.'}</p>}
              {Object.entries(verification.checks).map(([key, item]) => <div key={key}>
                <strong>{evidenceLabels[key] ?? key}</strong><span className={`net-chip ${item.status}`}>{item.status}</span>
                <p>{item.detail}</p>
                {typeof item.address === 'string' && <small>IP đầu ra: {showPublicIP ? item.address : '••••••••'} <button className="net-text-button" type="button" onClick={() => setShowPublicIP(!showPublicIP)}>{showPublicIP ? 'Ẩn' : 'Hiện'}</button></small>}
                {typeof item.country === 'string' && <small>{[item.city, item.country].filter(Boolean).join(', ')}</small>}
              </div>)}
            </div>}
          </section>
          <section className="net-card"><h3>Phạm vi kiểm chứng</h3>
            <dl className="net-details">
              <div><dt>WebRTC</dt><dd>Chưa đo trên trình duyệt đang đi qua tunnel</dd></div>
              <div><dt>Vị trí khu vực</dt><dd>Lab dùng IP đầu ra của máy Docker</dd></div>
              <div><dt>Khóa WireGuard</dt><dd>Khóa riêng nằm trong Data Plane</dd></div>
              <div><dt>RBAC</dt><dd>{user.role}</dd></div>
            </dl>
          </section></div>}
        {tab === 'monitoring' && <div className="network-grid">
          <section className="net-card"><h3>Telemetry hiện tại</h3><dl className="net-metrics">
            <div><dt>Latency</dt><dd>{fmt(metric?.latency_ms, ' ms')}</dd></div>
            <div><dt>Packet loss</dt><dd>{fmt(metric?.packet_loss_pct, '%')}</dd></div>
            <div><dt>CPU {metric?.cpu_scope === 'gateway' ? 'gateway' : 'agent'}</dt><dd>{fmt(metric?.cpu_percent, '%')}</dd></div>
            <div><dt>RAM {metric?.memory_scope === 'gateway' ? 'gateway' : 'agent'}</dt><dd>{fmt(metric?.memory_percent, '%')}</dd></div>
            <div><dt>Throughput</dt><dd>{fmt(metric?.throughput_mbps, ' Mbps')}</dd></div>
            <div><dt>Kết nối</dt><dd>{fmt(metric?.active_connections)}</dd></div>
          </dl><p className="net-hint">Control Plane đọc số liệu định kỳ. Dấu — cho biết chỉ số chưa đo được. Băng thông khả dụng cần phép đo năng lực đường truyền riêng.</p></section>
          <section className="net-card"><h3>Lịch sử số đo gần nhất</h3>
            <div className="net-table-wrap"><table className="net-table"><thead><tr><th>Thời gian</th><th>Latency</th><th>Loss</th><th>Mbps</th></tr></thead>
              <tbody>{metricsHistory.slice().reverse().map((item, index) => <tr key={index}><td>{dateTime(item.monitored_at)}</td><td>{fmt(item.latency_ms, ' ms')}</td><td>{fmt(item.packet_loss_pct, '%')}</td><td>{fmt(item.throughput_mbps)}</td></tr>)}</tbody></table></div>
          </section>
          <section className="net-card net-full"><h3>Lịch sử phiên kết nối</h3>
            <div className="net-table-wrap"><table className="net-table"><thead><tr><th>Gateway</th><th>Bắt đầu</th><th>Kết thúc</th><th>Trạng thái</th></tr></thead>
              <tbody>{sessions.map((session) => <tr key={session.id}><td>{session.gateway_id}</td><td>{dateTime(session.started_at)}</td><td>{dateTime(session.ended_at)}</td><td>{session.state}</td></tr>)}</tbody></table></div>
          </section>
        </div>}
        {tab === 'accounts' && <NetworkAccounts api={api} current={user} active />}
      </main>
    </>}
    <footer className="net-footer"><Network /> Control Plane quản lý · Data Plane truyền tải WireGuard</footer>
  </div>
}
