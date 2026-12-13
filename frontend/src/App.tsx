import { useCallback, useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { AttendanceDemo } from './components/AttendanceDemo'
import { DeviceLocation } from './components/DeviceLocation'
import type { DevicePoint } from './components/DeviceLocation'
import { GeoSimulator } from './components/GeoSimulator'
import { PointEditor } from './components/PointEditor'
import { MapView } from './components/MapView'
import type { MapMode } from './components/MapView'
import { ResultTable } from './components/ResultTable'
import { API } from './location'
import type { Coordinates, EvaluationResult, SimulationStatus } from './types'
import './App.css'

export default function App() {
  const [device, setDevice] = useState<DevicePoint | null>(null)
  const [real, setReal] = useState<Coordinates | null>(null)
  const [target, setTarget] = useState<Coordinates | null>(null)
  const [simulation, setSimulation] = useState<Coordinates | null>(null)
  const [focus, setFocus] = useState<Coordinates | null>(null)
  const [mapMode, setMapMode] = useState<MapMode>('target')
  const [accuracy, setAccuracy] = useState('10')
  const [status, setStatus] = useState<SimulationStatus | null>(null)
  const [action, setAction] = useState<'start' | 'stop' | null>(null)
  const [syncError, setSyncError] = useState('')
  const [actionError, setActionError] = useState('')
  const [results, setResults] = useState<EvaluationResult[]>([])
  const mutation = useRef({ version: 0, pending: false })
  const selectDevice = useCallback((value: DevicePoint) => {
    setDevice(value)
    setFocus(value.point)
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
        setSyncError('')
      } catch {
        if (controller.signal.aborted || version !== mutation.current.version) return
        setStatus(null)
        setSyncError('Không thể đồng bộ phiên mô phỏng. Hãy kiểm tra kết nối backend.')
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(sync, 1000)
      }
    }

    void sync()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  function selectPoint(kind: MapMode, point: Coordinates, recenter = false) {
    if (kind === 'target') setTarget(point)
    else if (kind === 'simulation') setSimulation(point)
    else setDevice({ point, label: 'Vị trí gốc chọn trên bản đồ' })
    if (recenter) setFocus(point)
  }

  async function updateSession(next: 'start' | 'stop') {
    if (mutation.current.pending || (next === 'start' && !simulation)) return
    mutation.current = { version: mutation.current.version + 1, pending: true }
    setAction(next)
    setActionError('')
    try {
      const { data } = await axios.post<SimulationStatus>(
        `${API}/api/simulation/${next}`, next === 'start' ? simulation : undefined, { timeout: 5000 },
      )
      setStatus(data)
      setSyncError('')
    } catch {
      setStatus(null)
      setActionError(next === 'start' ? 'Không thể bắt đầu mô phỏng.' : 'Không xác nhận được việc dừng mô phỏng.')
    } finally {
      mutation.current.pending = false
      setAction(null)
    }
  }

  const active = action === 'stop' || status?.active === true
  const effective = action === 'stop' ? real : status?.active ? status.coordinates : status ? real : null
  const source = effective ? (action !== 'stop' && status?.active ? 'Mô phỏng' : 'Thiết bị thật') : null

  return (
    <main className="workspace" aria-label="GeoGuard">
      <MapView device={device} target={target} simulation={simulation} focus={focus}
        mode={mapMode} onMode={setMapMode} onPick={selectPoint} />
      <GeoSimulator active={active} ready={status !== null} action={action}
        canStart={simulation !== null} onAction={updateSession} error={actionError || syncError}
        panels={[
          <DeviceLocation device={device} onDevice={selectDevice} onReal={setReal} />,
          <PointEditor kind="target" point={target} onSelect={(point) => selectPoint('target', point, true)} />,
          <>
            <PointEditor kind="simulation" point={simulation}
              onSelect={(point) => selectPoint('simulation', point, true)} />
            <AttendanceDemo key={JSON.stringify([status?.session_id, target, effective, source])}
              device={effective} target={target} source={source} accuracy={accuracy} onAccuracy={setAccuracy}
              onResult={(result) => setResults((current) => [result, ...current])} />
            {results.length > 0 && <details className="panel-card result-history">
              <summary>Lịch sử đánh giá ({results.length})</summary>
              <ResultTable results={results} />
            </details>}
          </>,
        ]} />
    </main>
  )
}
