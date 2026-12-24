import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { Activity, ArrowLeft, ArrowRight, ChartNoAxesCombined, Globe2, Lock, LogOut, Network, Router, ShieldCheck, Users, Wifi } from 'lucide-react'
import type { Coordinates } from '../types'
import type { AuthResponse, AuthStatus, FailoverEvent, Gateway, GatewayMonitoringSample, LabOutage, MonitoringSample, NetworkState, RecoveryStatus, Recommendation, SecurityReport, SessionRecord, User, Weights } from '../networkTypes'
import { dateTime, failoverOutcomeLabels, fmt } from '../networkFormat'
import { networkClient, networkError } from '../networkApi'
import { REGIONS } from '../networkRegions'
import { NetworkAuth } from './NetworkAuth'
import { NetworkBenchmark } from './NetworkBenchmark'
import { NetworkAccounts } from './NetworkAccounts'
import { NetworkGatewayManager } from './NetworkGatewayManager'
import { NetworkLabDemo } from './NetworkLabDemo'
import { NetworkLocationTools } from './NetworkLocationTools'
import { NetworkMap } from './NetworkMap'
import { NetworkRouting } from './NetworkRouting'
import { FailoverTimeline, NetworkMonitoring } from './NetworkMonitoring'
import './network.css'

const navigation = [
  { id: 'overview', label: 'Overview', Icon: Activity },
  { id: 'location', label: 'Location', Icon: Globe2 },
  { id: 'vpn', label: 'VPN', Icon: Wifi },
  { id: 'gateways', label: 'Gateways', Icon: Router },
  { id: 'routing', label: 'Routing', Icon: Router },
  { id: 'security', label: 'Security', Icon: Lock },
  { id: 'monitoring', label: 'Monitoring', Icon: ChartNoAxesCombined },
  { id: 'accounts', label: 'Accounts', Icon: Users },
] as const
type Tab = (typeof navigation)[number]['id']
const stateLabels = { disconnected: 'Đã ngắt', connecting: 'Đang kết nối', connected: 'Đã kết nối', error: 'Lỗi kết nối', unavailable: 'Agent không khả dụng' }
const defaultWeights: Weights = { latency: 0.35, packet_loss: 0.30, load: 0.20, bandwidth: 0.15 }
const evidenceLabels: Record<string, string> = { route: 'Định tuyến', ipv6: 'IPv6', dns: 'DNS', public_ip: 'Public IP đầu ra', kill_switch: 'Kill switch', handshake: 'WireGuard handshake', tunnel_probe: 'Kiểm tra tunnel', webrtc: 'WebRTC', location: 'Vị trí đầu ra' }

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
  const [selectedGatewayId, setSelectedGatewayId] = useState<string | null>(null)
  const [verification, setVerification] = useState<SecurityReport | null>(null)
  const [recovery, setRecovery] = useState<RecoveryStatus | null>(null)
  const [previousPublicIP, setPreviousPublicIP] = useState<string | null>(null)
  const [currentPublicIP, setCurrentPublicIP] = useState<string | null>(null)
  const [showPublicIP, setShowPublicIP] = useState(false)
  const [sessions, setSessions] = useState<SessionRecord[]>([])
  const [metricsHistory, setMetricsHistory] = useState<MonitoringSample[]>([])
  const [gatewayHistory, setGatewayHistory] = useState<GatewayMonitoringSample[]>([])
  const [failoverEvents, setFailoverEvents] = useState<FailoverEvent[]>([])
  const [labOutage, setLabOutage] = useState<LabOutage | null>(null)
  const [syncedAt, setSyncedAt] = useState<string | null>(null)
  const statusIdentity = useRef<string | null>(null)
  const failoverIdentity = useRef<string | null>(null)
  const verificationGeneration = useRef(0)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const [inspected, setInspected] = useState<Coordinates | null>(null)
  const [focus, setFocus] = useState<Coordinates | null>(null)
  const [picked, setPicked] = useState<Coordinates | null>(null)

  const invalidateVerification = useCallback(() => {
    verificationGeneration.current += 1
    setVerification(null)
    setShowPublicIP(false)
  }, [])

  const acceptStatus = useCallback((data: NetworkState) => {
    const identity = `${data.available}:${data.state}:${data.gateway_id ?? ''}`
    if (statusIdentity.current !== null && statusIdentity.current !== identity) invalidateVerification()
    statusIdentity.current = identity
    setStatus(data)
  }, [invalidateVerification])

  const acceptFailoverEvents = useCallback((events: FailoverEvent[]) => {
    const event = events[0]
    const identity = event ? `${event.id}:${event.outcome}:${event.target_gateway_id ?? ''}` : ''
    if (failoverIdentity.current !== null && failoverIdentity.current !== identity) invalidateVerification()
    failoverIdentity.current = identity
    setFailoverEvents(events)
  }, [invalidateVerification])

  const clearSession = useCallback(() => {
    currentToken.current = null
    statusIdentity.current = null; failoverIdentity.current = null; verificationGeneration.current += 1
    setToken(null); setUser(null); setStatus(null); setGateways([]); setSessions([])
    setRecommendation(null); setSelectedGatewayId(null); setVerification(null); setRecovery(null); setMetricsHistory([])
    setGatewayHistory([]); setFailoverEvents([]); setLabOutage(null); setSyncedAt(null)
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
        const [s, g, h, r, m, gm, f, outage] = await Promise.all([
          api.get<NetworkState>('/status', { signal: controller.signal }),
          api.get<Gateway[]>('/gateways', { signal: controller.signal }),
          api.get<SessionRecord[]>('/sessions', { signal: controller.signal }),
          api.get<RecoveryStatus>('/recovery', { signal: controller.signal }),
          api.get<MonitoringSample[]>('/monitoring/history', { params: { limit: 100 }, signal: controller.signal }),
          api.get<GatewayMonitoringSample[]>('/monitoring/gateways/history', { params: { limit: 100 }, signal: controller.signal }),
          api.get<FailoverEvent[]>('/failover/events', { signal: controller.signal }),
          api.get<LabOutage>('/lab/outage', { signal: controller.signal }).catch((failure) => {
            if (isAxiosError(failure) && failure.response?.status === 401) throw failure
            return null
          }),
        ])
        if (controller.signal.aborted || currentToken.current !== token) return
        acceptStatus(s.data); setGateways(g.data); setSessions(h.data); setRecovery(r.data); setPollError('')
        setMetricsHistory(m.data); setGatewayHistory(gm.data); acceptFailoverEvents(f.data); setLabOutage(outage?.data ?? null); setSyncedAt(new Date().toISOString())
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
  }, [api, user, token, revision, clearSession, acceptStatus, acceptFailoverEvents])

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
    setRegion(id); setRecommendation(null); setSelectedGatewayId(null)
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
      setSelectedGatewayId(data.selected_gateway_id)
    })
  }

  async function connect(operation: 'connect' | 'reconnect') {
    if (!selectedGatewayId || !recommendation?.candidates.some((candidate) => candidate.gateway_id === selectedGatewayId && candidate.eligible)) return
    await perform(operation, async (isCurrent) => {
      const { data } = await api.post<NetworkState>(`/${operation}`, { gateway_id: selectedGatewayId, region, weights })
      if (!isCurrent()) return
      acceptStatus(data); invalidateVerification(); setRevision((value) => value + 1)
    })
  }

  async function connectBest() {
    await perform('connect-best', async (isCurrent) => {
      const { data: best } = await api.post<Recommendation>('/routing/recommend', { region, weights })
      if (!isCurrent()) return
      setRecommendation(best); setSelectedGatewayId(best.selected_gateway_id)
      if (!best.selected_gateway_id) return
      const { data } = await api.post<NetworkState>('/connect', { gateway_id: best.selected_gateway_id, region, weights })
      if (!isCurrent()) return
      acceptStatus(data); invalidateVerification(); setRevision((value) => value + 1)
    })
  }

  async function disconnect() {
    await perform('disconnect', async (isCurrent) => {
      const { data } = await api.post<NetworkState>('/disconnect')
      if (!isCurrent()) return
      acceptStatus(data); invalidateVerification(); setRevision((value) => value + 1)
    })
  }

  async function verify(publicIP: boolean) {
    await perform('verify', async (isCurrent) => {
      const generation = verificationGeneration.current
      const { data } = await api.get<SecurityReport>('/security/verify', { params: { public_ip: publicIP } })
      if (!isCurrent() || generation !== verificationGeneration.current) return
      if (data.available && data.gateway_id !== status?.gateway_id) {
        invalidateVerification(); setRevision((value) => value + 1); return
      }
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

  async function setDemoOutage(gatewayId: string | null) {
    if (user?.role !== 'admin') return
    const action = gatewayId ? 'outage' : 'restore'
    await perform(action, async (isCurrent) => {
      const { data } = await api.post<LabOutage>(`/lab/${action}`, gatewayId ? { gateway_id: gatewayId } : {})
      if (!isCurrent()) return
      setLabOutage(data)
      invalidateVerification()
      setRevision((value) => value + 1)
    })
  }

  const canOperate = user?.role === 'admin' || user?.role === 'operator'
  const lab = status?.configured_gateway_ids.some((id) => id.startsWith('lab-')) ?? false
  const state = status?.state ?? 'unavailable'
  const activeGatewayId = state === 'connected' ? status?.gateway_id ?? null : null
  const lastFailover = recovery?.last_event ?? failoverEvents[0]
  const appliedWeights = recovery?.weights
  const appliedWeightTotal = appliedWeights ? Object.values(appliedWeights).reduce((total, value) => total + value, 0) : 0
  const weightsValid = Object.values(weights).every((value) => Number.isFinite(value) && value >= 0 && value <= 1) && Object.values(weights).some((value) => value > 0)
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
      <div><dt>Gateway đã cấp cấu hình</dt><dd>{status?.available ? status.configured_gateway_ids.length : '—'}</dd></div>
      <div><dt>Kill switch</dt><dd>{status?.checks?.kill_switch_active === true ? 'Đang bật' : status?.checks?.kill_switch_active === false ? 'Đang tắt' : '—'}</dd></div>
    </dl>
    {status?.reason && <p className="net-hint">{status.reason}</p>}
    <button className="net-button danger" type="button" disabled={!canOperate || Boolean(busy) || !status?.available || state === 'disconnected'}
      onClick={() => void disconnect()}>Ngắt phiên</button>
    <label className="net-recovery-toggle">
      <input type="checkbox" checked={recovery?.enabled === true} disabled={!canOperate || Boolean(busy) || !recovery?.available}
        onChange={(event) => void updateRecovery(event.target.checked)} />
      Tự động khôi phục kết nối
    </label>
    <p className="net-hint">Khi tunnel gặp sự cố, GeoGuard xếp hạng các Gateway đủ điều kiện và chuyển tuyến tự động. Failover giữ kill switch trong lúc thử kết nối.</p>
    <div className="net-recovery-status">
      <span className={`net-chip ${recovery?.armed ? 'healthy' : 'unknown'}`}>{recovery?.enabled === true ? recovery.armed ? 'Sẵn sàng failover' : 'Chờ phiên kết nối' : recovery?.enabled === false ? 'Failover đã tắt' : 'Chờ trạng thái failover'}</span>
      <span>Số lần thử: <strong>{recovery?.attempts ?? '—'}</strong></span>
    </div>
    {appliedWeights && appliedWeightTotal > 0 && (recovery?.region || recovery?.armed) && <div className="net-applied-weights">
      <strong>Trọng số failover của phiên{recovery?.region ? ` · ${recovery.region}` : ''}</strong>
      <span>Độ trễ {fmt(appliedWeights.latency / appliedWeightTotal * 100, '%')} · Mất gói {fmt(appliedWeights.packet_loss / appliedWeightTotal * 100, '%')} · Tải {fmt(appliedWeights.load / appliedWeightTotal * 100, '%')} · Băng thông {fmt(appliedWeights.bandwidth / appliedWeightTotal * 100, '%')}</span>
    </div>}
    {recovery?.reason && <p className="net-hint">{recovery.reason}</p>}
    {lastFailover && <div className="net-last-failover">
      <div className="net-section-head"><strong>Lần chuyển gần nhất</strong><span className={`net-chip ${lastFailover.outcome}`}>{failoverOutcomeLabels[lastFailover.outcome] ?? lastFailover.outcome}</span></div>
      <p className="net-failover-route">{lastFailover.source_gateway_id}<ArrowRight size={14}/>{lastFailover.target_gateway_id ?? '—'}</p>
      <small>{dateTime(lastFailover.started_at)} · {lastFailover.outcome === 'no_candidate' ? 'Chưa thử chuyển' : fmt(lastFailover.duration_ms, ' ms')}</small>
      {lastFailover.reason && <p className="net-hint">{lastFailover.reason}</p>}
    </div>}
  </section>

  const routingCard = <NetworkRouting gateways={gateways} region={region} regionOptions={regionOptions} weights={weights}
    weightsValid={weightsValid} recommendation={recommendation} selectedGatewayId={selectedGatewayId} activeGatewayId={activeGatewayId}
    state={state} busy={Boolean(busy)} canOperate={canOperate} onRegion={chooseRegion}
    onWeights={(value) => { setWeights(value); setRecommendation(null); setSelectedGatewayId(null) }}
    onRecommend={() => void recommend()} onSelect={setSelectedGatewayId} onConnect={(operation) => void connect(operation)}
    onConnectBest={() => void connectBest()} />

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
        {pollError && <p className="net-error" role="alert">{pollError} {syncedAt && `Số liệu hiển thị từ lần đồng bộ ${dateTime(syncedAt)}.`}</p>}
        {error && <p className="net-error" role="alert">{error}</p>}
        {(tab === 'overview' || tab === 'location' || tab === 'gateways') &&
          <NetworkMap gateways={gateways} region={region} onRegion={chooseRegion} inspected={inspected} egress={egressPoint} focus={focus}
            onPoint={tab === 'location' ? setPicked : undefined} />}
        {tab === 'overview' && <div className="network-grid">{connectionCard}{routingCard}</div>}
        {tab === 'location' && <NetworkLocationTools api={api} pickedPoint={picked}
          onInspect={(point) => { if (currentToken.current === token) { setInspected(point); setFocus(point) } }}
          onPlace={(point, country) => { if (currentToken.current === token) { if (country) chooseRegion(country.toUpperCase()); setFocus(point) } }} />}
        {tab === 'routing' && <div className="network-grid">{routingCard}{connectionCard}</div>}
        {tab === 'vpn' && <div className="network-grid">{connectionCard}{routingCard}
          <section className="net-card"><h3>Luồng truyền tải</h3><div className="net-flow"><span>Client Agent</span><ArrowLeft className="flow-arrow" /><span>WireGuard Gateway</span><ArrowLeft className="flow-arrow" /><span>Internet</span></div>
            <p>Control Plane dùng API riêng. Tunnel và firewall thực thi bên trong mạng Docker lab; ứng dụng Windows tiếp tục dùng kết nối thông thường.</p></section>
          <FailoverTimeline events={failoverEvents} /></div>}
        {tab === 'gateways' && <NetworkGatewayManager api={api} gateways={gateways} activeGatewayId={activeGatewayId} role={user.role} onChange={() => setRevision((value) => value + 1)} />}
        {tab === 'security' && <div className="network-grid">
          <section className="net-card security-card"><div className="net-section-head"><h3>Xác minh Data Plane</h3><Lock /></div>
            <div className="net-actions"><button className="net-button primary" disabled={!canOperate || Boolean(busy) || !status?.available} onClick={() => void verify(false)}>Kiểm tra cấu hình &amp; tuyến</button>
              <button className="net-button secondary" disabled={!canOperate || Boolean(busy) || !status?.available} onClick={() => void verify(true)}>Xác minh thêm Public IP</button></div>
            <p className="net-hint">Kết quả dựa trên bằng chứng từ agent. Truy vấn IP đầu ra diễn ra khi bạn bấm kiểm tra.</p>
            {verification && <div className="net-evidence">
              <p>Gateway: {verification.gateway_id ?? '—'} · Kiểm tra lúc {dateTime(verification.checked_at)}</p>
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
        {tab === 'monitoring' && <NetworkMonitoring status={status} gateways={gateways} history={metricsHistory}
          gatewayHistory={gatewayHistory} sessions={sessions} failoverEvents={failoverEvents} syncedAt={syncedAt}>
          <NetworkLabDemo outage={labOutage} status={status} gateways={gateways} recovery={recovery}
            events={failoverEvents} isAdmin={user.role === 'admin'} busy={busy} stale={Boolean(pollError)}
            onChange={(gatewayId) => void setDemoOutage(gatewayId)} />
          <NetworkBenchmark api={api} gatewayId={activeGatewayId} canOperate={canOperate} busy={busy}
            outageActive={labOutage?.active === true} perform={perform} />
        </NetworkMonitoring>}
        {tab === 'accounts' && <NetworkAccounts api={api} current={user} active />}
      </main>
    </>}
    <footer className="net-footer"><Network /> Control Plane quản lý · Data Plane truyền tải WireGuard</footer>
  </div>
}
