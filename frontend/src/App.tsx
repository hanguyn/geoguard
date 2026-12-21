import { useCallback, useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { AttendanceDemo } from './components/AttendanceDemo'
import { DeviceLocation } from './components/DeviceLocation'
import type { DevicePoint } from './components/DeviceLocation'
import { GeoSimulator } from './components/GeoSimulator'
import { ScenarioSetup } from './components/ScenarioSetup'
import { MapView } from './components/MapView'
import type { MapMode, PointMode } from './components/MapView'
import { ResultTable } from './components/ResultTable'
import { API } from './location'
import type { BrowserPosition, Coordinates, EvaluationResult, SimulationStatus } from './types'
import './App.css'

type Action = 'start' | 'stop' | 'verify' | 'run'

function resultKey(target: Coordinates | null, session: string | null, real: BrowserPosition | null, accuracy: string, profile: string) {
  return JSON.stringify([target, session, session ? null : real, accuracy, profile])
}

export default function App() {
  const [device, setDevice] = useState<DevicePoint | null>(null)
  const [real, setReal] = useState<BrowserPosition | null>(null)
  const [target, setTarget] = useState<Coordinates | null>(null)
  const [simulation, setSimulation] = useState<Coordinates | null>(null)
  const [focus, setFocus] = useState<Coordinates | null>(null)
  const [mapMode, setMapMode] = useState<MapMode>('browse')
  const [accuracy, setAccuracy] = useState('10')
  const [profile, setProfile] = useState('none')
  const [status, setStatus] = useState<SimulationStatus | null>(null)
  const [action, setAction] = useState<Action | null>(null)
  const [syncError, setSyncError] = useState('')
  const [actionError, setActionError] = useState('')
  const [result, setResult] = useState<{ key: string; value: EvaluationResult } | null>(null)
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

  async function execute(next: Action) {
    if (mutation.current.pending || !status) return
    if ((next === 'start' || next === 'run') && !simulation) return
    if ((next === 'verify' || next === 'run') && !target) return
    if ((next === 'verify' || next === 'run') && accuracy.trim() &&
        (!Number.isFinite(Number(accuracy)) || Number(accuracy) < 0)) {
      setActionError('Sai số phải là số không âm hoặc để trống.')
      return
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
          `${API}/api/simulation/${operation}`, operation === 'start' ? simulation : undefined, { timeout: 5000 },
        )
        session = data
        setStatus(data)
        setSyncError('')
      }
      if (next === 'verify' || next === 'run') {
        const sessionId = session.session_id
        const { data } = await axios.post<EvaluationResult>(`${API}/api/verify`, {
          target,
          ...(sessionId ? { session_id: sessionId } : {
            device: real?.coordinates,
            observed_at: real ? new Date(real.observedAt).toISOString() : undefined,
          }),
          accuracy_m: accuracy.trim() ? Number(accuracy) : null,
          geoip_profile_id: profile,
        }, { timeout: 5000 })
        setResult({ key: resultKey(target, sessionId, real, accuracy, profile), value: data })
        setResultsRevision((current) => current + 1)
      }
    } catch (error) {
      const detail = axios.isAxiosError(error) ? error.response?.data?.detail : undefined
      setActionError(typeof detail === 'string' ? detail : 'Thao tác thất bại. Hãy kiểm tra kết nối và thử lại.')
    } finally {
      mutation.current.pending = false
      setAction(null)
    }
  }

  const sessionId = action === 'stop' ? null : status?.session_id ?? null
  const effective = sessionId ? status?.coordinates ?? null : status ? real?.coordinates ?? null : null
  const currentResult = result?.key === resultKey(target, sessionId, real, accuracy, profile) ? result.value : null

  return (
    <main className="workspace" aria-label="GeoGuard">
      <MapView device={device} target={target} simulation={simulation} activePoint={sessionId ? status?.coordinates ?? null : null}
        focus={focus} mode={mapMode} onMode={setMapMode} onPick={selectPoint} />
      <GeoSimulator active={Boolean(status?.active)} ready={status !== null} action={action}
        canStart={Boolean(target && simulation)} onAction={execute} error={actionError || syncError}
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
              ready={status !== null} busy={action !== null} result={currentResult}
              onVerify={() => execute('verify')} onStart={() => execute('start')} />
          </>,
          <DeviceLocation device={device} onDevice={selectDevice} onReal={setReal} />,
          <ResultTable revision={resultsRevision} />,
        ]} />
    </main>
  )
}
