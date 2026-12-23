import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { AttendanceDemo } from './components/AttendanceDemo'
import { Dashboard } from './components/Dashboard'
import { DemoPanel } from './components/DemoPanel'
import type { DemoProgress } from './components/DemoPanel'
import { DeviceLocation } from './components/DeviceLocation'
import type { DevicePoint } from './components/DeviceLocation'
import { GeoSimulator } from './components/GeoSimulator'
import { ScenarioSetup } from './components/ScenarioSetup'
import { LocationComparison } from './components/LocationComparison'
import { MapView } from './components/MapView'
import type { MapMode, PointMode } from './components/MapView'
import { ResultTable } from './components/ResultTable'
import type { DemoConfiguration, DemoScenario } from './demoCases'
import { API } from './location'
import type { BrowserPosition, Coordinates, EvaluationResult, GeoIPProfile, LiveGeoIPLookup, SimulationStatus } from './types'
import './App.css'

const LiveGeoIPPanel = lazy(() => import('./components/LiveGeoIPPanel').then((module) => ({ default: module.LiveGeoIPPanel })))
const NetworkConsole = lazy(() => import('./components/NetworkConsole').then((module) => ({ default: module.NetworkConsole })))

type Action = 'start' | 'stop' | 'verify' | 'run'
const disabledGeoIP: GeoIPProfile = { id: 'none', label: 'Không dùng GeoIP', coordinates: null }

function resultKey(target: Coordinates | null, session: string | null, real: BrowserPosition | null, accuracy: string, profile: string) {
  return JSON.stringify([target, session, session ? null : real, accuracy, profile])
}

function LocationWorkspace({ onNetwork }: { onNetwork: () => void }) {
  const [tab, setTab] = useState(0)
  const [device, setDevice] = useState<DevicePoint | null>(null)
  const [real, setReal] = useState<BrowserPosition | null>(null)
  const [target, setTarget] = useState<Coordinates | null>(null)
  const [simulation, setSimulation] = useState<Coordinates | null>(null)
  const [focus, setFocus] = useState<Coordinates | null>(null)
  const [mapMode, setMapMode] = useState<MapMode>('browse')
  const [accuracy, setAccuracy] = useState('10')
  const [profile, setProfile] = useState('none')
  const [profiles, setProfiles] = useState<GeoIPProfile[]>([disabledGeoIP])
  const [profileError, setProfileError] = useState(false)
  const [liveLookup, setLiveLookup] = useState<LiveGeoIPLookup | null>(null)
  const [previousLookup, setPreviousLookup] = useState<LiveGeoIPLookup | null>(null)
  const [livePending, setLivePending] = useState(false)
  const [liveError, setLiveError] = useState('')
  const [liveNow, setLiveNow] = useState(() => Date.now())
  const liveRequest = useRef<AbortController | null>(null)
  const [status, setStatus] = useState<SimulationStatus | null>(null)
  const [action, setAction] = useState<Action | null>(null)
  const [syncError, setSyncError] = useState('')
  const [actionError, setActionError] = useState('')
  const [result, setResult] = useState<{ key: string; value: EvaluationResult } | null>(null)
  const [demoProgress, setDemoProgress] = useState<DemoProgress | null>(null)
  const [resultsRevision, setResultsRevision] = useState(0)
  const mutation = useRef({ version: 0, pending: false })
  const userSelectedOrigin = useRef(false)
  const selectDevice = useCallback((value: DevicePoint, explicit = false) => {
    if (value.label === 'Vị trí thực tế từ trình duyệt' && userSelectedOrigin.current && !explicit) return
    setDevice(value)
    if (explicit || value.label !== 'Vị trí thực tế từ trình duyệt') {
      userSelectedOrigin.current = true
      setFocus(value.point)
    } else {
      setFocus((current) => current ?? value.point)
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function sync() {
      const version = mutation.current.version
      try {
        if (mutation.current.pending) return
        const { data } = await axios.get<SimulationStatus>(`${API}/api/simulation/status`, {
          signal: controller.signal, timeout: 4000,
        })
        if (controller.signal.aborted || version !== mutation.current.version) return
        setStatus(data)
        if (data.coordinates) setSimulation((current) => current ?? data.coordinates)
        setSyncError('')
      } catch {
        if (controller.signal.aborted || version !== mutation.current.version) return
        setStatus(null)
        setSyncError('Không kết nối được backend. Hệ thống sẽ tự thử lại.')
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(sync, 1000)
      }
    }
    void sync()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function loadProfiles() {
      try {
        const { data } = await axios.get<GeoIPProfile[]>(`${API}/api/geoip/profiles`, {
          timeout: 5000, signal: controller.signal,
        })
        if (controller.signal.aborted) return
        setProfiles(data)
        setProfileError(false)
      } catch {
        if (controller.signal.aborted) return
        setProfileError(true)
        timer = setTimeout(loadProfiles, 5000)
      }
    }
    void loadProfiles()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  useEffect(() => {
    if (!liveLookup) return
    const timer = setInterval(() => setLiveNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [liveLookup])
  useEffect(() => () => liveRequest.current?.abort(), [])

  async function lookupGeoIP() {
    if (liveRequest.current) return
    const controller = new AbortController()
    liveRequest.current = controller
    setLivePending(true)
    setLiveError('')
    try {
      const { data } = await axios.post<LiveGeoIPLookup>(`${API}/api/geoip/live`, undefined, {
        timeout: 12000, signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setPreviousLookup(liveLookup)
      setLiveLookup(data)
      setLiveNow(Date.now())
      setProfile((current) => current === liveLookup?.profile.id ? data.profile.id : current)
    } catch (error) {
      if (controller.signal.aborted) return
      const detail = axios.isAxiosError(error) ? error.response?.data?.detail : undefined
      setLiveError(typeof detail === 'string' ? detail : 'Không tra cứu được GeoIP thực tế. Hãy kiểm tra kết nối rồi thử lại.')
    } finally {
      liveRequest.current = null
      if (!controller.signal.aborted) setLivePending(false)
    }
  }

  function selectPoint(kind: PointMode, point: Coordinates, recenter = false) {
    if (kind === 'target') setTarget(point)
    else if (kind === 'simulation') setSimulation(point)
    else {
      userSelectedOrigin.current = true
      setDevice({ point, label: 'Vị trí gốc chọn trên bản đồ' })
    }
    setMapMode('browse')
    if (recenter) setFocus(point)
  }

  async function execute(next: Action, configuration?: DemoConfiguration) {
    if (mutation.current.pending || !status) return null
    const runTarget = configuration?.target ?? target
    const runPoint = configuration?.simulation ?? simulation
    const runAccuracy = configuration?.accuracy ?? accuracy
    const runProfile = configuration?.profile ?? profile
    if ((next === 'start' || next === 'run') && !runPoint) return null
    if ((next === 'verify' || next === 'run') && !runTarget) return null
    if ((next === 'verify' || next === 'run') && runProfile.startsWith('live:') &&
        (liveLookup?.profile.id !== runProfile || Date.now() >= Date.parse(liveLookup.expires_at))) {
      setActionError('GeoIP thực tế đã hết hạn. Hãy tra cứu lại trong tab So sánh hoặc chọn nguồn khác.')
      return null
    }
    if ((next === 'verify' || next === 'run') && runAccuracy.trim() &&
        (!Number.isFinite(Number(runAccuracy)) || Number(runAccuracy) < 0)) {
      setActionError('Sai số phải là số không âm hoặc để trống.')
      return null
    }
    mutation.current = { version: mutation.current.version + 1, pending: true }
    setAction(next)
    setActionError('')
    setResult(null)
    try {
      let session = status
      if (next === 'start' || next === 'run' || next === 'stop') {
        const operation = next === 'stop' ? 'stop' : 'start'
        const { data } = await axios.post<SimulationStatus>(
          `${API}/api/simulation/${operation}`, operation === 'start' ? runPoint : undefined, { timeout: 5000 },
        )
        session = data
        setStatus(data)
        setSyncError('')
      }
      let evaluation: EvaluationResult | null = null
      if (next === 'verify' || next === 'run') {
        const sessionId = session.session_id
        const { data } = await axios.post<EvaluationResult>(`${API}/api/verify`, {
          target: runTarget,
          ...(sessionId ? { session_id: sessionId } : {
            device: real?.coordinates,
            observed_at: real ? new Date(real.observedAt).toISOString() : undefined,
          }),
          accuracy_m: runAccuracy.trim() ? Number(runAccuracy) : null,
          geoip_profile_id: runProfile,
        }, { timeout: 5000 })
        evaluation = data
        setResult({ key: resultKey(runTarget, sessionId, real, runAccuracy, runProfile), value: data })
        setResultsRevision((current) => current + 1)
      }
      return { session, evaluation }
    } catch (error) {
      const detail = axios.isAxiosError(error) ? error.response?.data?.detail : undefined
      setActionError(typeof detail === 'string' ? detail : 'Thao tác thất bại. Hãy kiểm tra kết nối và thử lại.')
      return null
    } finally {
      mutation.current.pending = false
      setAction(null)
    }
  }

  function loadDemo(configuration: DemoConfiguration) {
    setTarget(configuration.target)
    setSimulation(configuration.simulation)
    setAccuracy(configuration.accuracy)
    setProfile(configuration.profile)
    setMapMode('browse')
    setFocus(configuration.target)
  }

  async function runDemo(scenario: DemoScenario) {
    if (mutation.current.pending || !status) return
    loadDemo(scenario.configuration)
    setDemoProgress(null)
    const outcome = await execute(scenario.kind === 'run' ? 'run' : 'start', scenario.configuration)
    if (outcome) setDemoProgress({
      caseId: scenario.id, sessionId: outcome.session.session_id, result: outcome.evaluation,
    })
  }

  async function continueDemo(scenario: DemoScenario) {
    if (!demoProgress?.sessionId || status?.session_id !== demoProgress.sessionId ||
        scenario.id !== demoProgress.caseId || mutation.current.pending) return
    if (scenario.kind === 'ttl' && (!status.started_at || Date.now() - Date.parse(status.started_at) <= 60000)) return
    loadDemo(scenario.configuration)
    const outcome = await execute(scenario.kind === 'stop' ? 'stop' : 'verify', scenario.configuration)
    if (outcome) setDemoProgress({
      caseId: scenario.id, sessionId: outcome.session.session_id, result: outcome.evaluation,
      stopped: scenario.kind === 'stop' && !outcome.session.active,
    })
  }

  const sessionId = action === 'stop' ? null : status?.session_id ?? null
  const activePoint = sessionId ? status?.coordinates ?? null : null
  const effective = sessionId ? activePoint : status ? real?.coordinates ?? null : null
  const currentResult = result?.key === resultKey(target, sessionId, real, accuracy, profile) ? result.value : null
  const liveExpired = Boolean(liveLookup && liveNow >= Date.parse(liveLookup.expires_at))
  const availableProfiles = liveLookup ? [...profiles, {
    ...liveLookup.profile,
    ...(liveExpired ? { label: `${liveLookup.profile.label} (đã hết hạn)`, coordinates: null } : {}),
  }] : profiles
  const selectedProfile = availableProfiles.find((item) => item.id === profile) ?? disabledGeoIP

  return (
    <main className="workspace" aria-label="GeoGuard">
      <MapView device={device} target={target} simulation={simulation} activePoint={activePoint}
        real={real?.coordinates ?? null} geoip={selectedProfile}
        focus={focus} mode={mapMode} onMode={setMapMode} onPick={selectPoint} />
      <GeoSimulator onOpenNetwork={onNetwork} tab={tab} onTab={setTab} active={Boolean(status?.active)} ready={status !== null} action={action}
        canStart={Boolean(target && simulation)} onAction={(next) => { void execute(next) }} error={actionError || syncError}
        panels={[
          <>
            <ScenarioSetup target={target} simulation={simulation} origin={device?.point ?? null}
              mode={mapMode} onMode={setMapMode}
              onTarget={(point) => selectPoint('target', point, true)}
              onSimulation={(point) => selectPoint('simulation', point, true)}
              onPreset={(point) => {
                selectPoint('simulation', point, true)
                setAccuracy('10')
              }} />
            <AttendanceDemo device={effective} draft={simulation} sessionId={sessionId} target={target}
              observedAt={sessionId ? status?.started_at ?? null : real ? new Date(real.observedAt).toISOString() : null}
              accuracy={accuracy} onAccuracy={setAccuracy} profile={profile} onProfile={setProfile}
              profiles={availableProfiles} profileError={profileError} visible={tab === 0}
              onOpenComparison={() => setTab(2)}
              ready={status !== null} busy={action !== null} result={currentResult}
              onVerify={() => { void execute('verify') }} onStart={() => { void execute('start') }} />
          </>,
          <DemoPanel ready={status !== null} busy={action !== null} sessionId={sessionId}
            startedAt={status?.started_at ?? null} hasReal={Boolean(real)}
            hasProfile={(id) => profiles.some((item) => item.id === id)}
            progress={demoProgress} onRun={(scenario) => { void runDemo(scenario) }}
            onContinue={(scenario) => { void continueDemo(scenario) }} onOrigin={() => setTab(3)} />,
          <>
            <section className="panel-card">
              <label><span id="comparison-geoip-label">Chọn nguồn GeoIP để so sánh</span>
                <select aria-labelledby="comparison-geoip-label" value={profile} onChange={(event) => setProfile(event.target.value)}>
                  {availableProfiles.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
                </select>
              </label>
              {profileError && <p className="notice" role="alert">Chưa tải được hồ sơ GeoIP.</p>}
            </section>
            {tab === 2 && <Suspense fallback={<p className="hint" role="status">Đang tải thông tin GeoIP…</p>}>
              <LiveGeoIPPanel lookup={liveLookup} previous={previousLookup}
                pending={livePending} error={liveError} expired={liveExpired}
                selected={Boolean(liveLookup && profile === liveLookup.profile.id)}
                onLookup={() => { void lookupGeoIP() }}
                onUse={() => { if (liveLookup && !liveExpired) setProfile(liveLookup.profile.id) }} />
            </Suspense>}
            <LocationComparison real={real?.coordinates ?? null} activePoint={activePoint}
              simulation={simulation} geoip={selectedProfile} target={target} />
          </>,
          <DeviceLocation device={device} onDevice={selectDevice} onReal={setReal} />,
          <Dashboard revision={resultsRevision} active={tab === 4} />,
          <ResultTable revision={resultsRevision} />,
        ]} />
    </main>
  )
}

export default function App() {
  const [networkOpen, setNetworkOpen] = useState(false)
  const [networkMounted, setNetworkMounted] = useState(false)
  function openNetwork() {
    setNetworkMounted(true)
    setNetworkOpen(true)
  }
  return <>
    <div inert={networkOpen}><LocationWorkspace onNetwork={openNetwork} /></div>
    {networkMounted && <div hidden={!networkOpen}>
      <Suspense fallback={<p role="status">Đang tải Control Plane…</p>}><NetworkConsole onBack={() => setNetworkOpen(false)} /></Suspense>
    </div>}
  </>
}