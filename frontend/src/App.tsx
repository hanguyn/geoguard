import { useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { AttendanceDemo } from './components/AttendanceDemo'
import { GeoSimulator } from './components/GeoSimulator'
import { MapView } from './components/MapView'
import { ResultTable } from './components/ResultTable'
import type { Coordinates, CoordinateInput, EvaluationResult } from './types'
import './App.css'

type SamplePoint = Coordinates & { label: string }
type Samples = { hanoi_device: SamplePoint; hcm_target: SamplePoint }

const fallback: Samples = {
  hanoi_device: { latitude: 21.0285, longitude: 105.8542, label: 'Dữ liệu mẫu thiết bị - Hà Nội' },
  hcm_target: { latitude: 10.7546, longitude: 106.6830, label: 'Địa điểm thử nghiệm - 139 Cao Đạt, Q5' },
}

function coordinateInput(point: Coordinates): CoordinateInput {
  return { latitude: String(point.latitude), longitude: String(point.longitude) }
}

function readCoordinates(input: CoordinateInput): Coordinates | null {
  if (!input.latitude.trim() || !input.longitude.trim()) return null
  const latitude = Number(input.latitude)
  const longitude = Number(input.longitude)
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
      Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null
  return { latitude, longitude }
}

export default function App() {
  const [samples, setSamples] = useState(fallback)
  const [sampleError, setSampleError] = useState('')
  const [gps, setGps] = useState<Coordinates | null>(null)
  const [gpsMessage, setGpsMessage] = useState('')
  const [gpsPending, setGpsPending] = useState(false)
  const [confirmed, setConfirmed] = useState<Coordinates | null>(null)
  const [editing, setEditing] = useState<CoordinateInput | null>(null)
  const [camera, setCamera] = useState<Coordinates | null>(null)
  const [results, setResults] = useState<EvaluationResult[]>([])
  const gpsRequest = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    axios.get<Samples>('http://127.0.0.1:8000/api/samples', {
      signal: controller.signal,
      timeout: 5000,
    }).then(({ data }) => setSamples(data)).catch(() => {
      if (!controller.signal.aborted) setSampleError('Không tải được mẫu từ API. Đang dùng mẫu tích hợp.')
    })
    return () => controller.abort()
  }, [])

  const device = gps ?? samples.hanoi_device
  const deviceLabel = gps ? 'Vị trí GPS trình duyệt' : samples.hanoi_device.label
  const target = confirmed ?? samples.hcm_target
  const input = editing ?? coordinateInput(target)
  const draft = readCoordinates(input)
  const changed = !draft || draft.latitude !== target.latitude || draft.longitude !== target.longitude

  function getGps() {
    if (!navigator.geolocation) {
      setGpsMessage('Trình duyệt không hỗ trợ GPS. Đang dùng mẫu Hà Nội.')
      setGps(null)
      return
    }
    const requestId = ++gpsRequest.current
    setGpsMessage('')
    setGpsPending(true)
    navigator.geolocation.getCurrentPosition(({ coords }) => {
      if (requestId !== gpsRequest.current) return
      const point = { latitude: coords.latitude, longitude: coords.longitude }
      setGps(point)
      setCamera(point)
      setGpsPending(false)
    }, (error) => {
      if (requestId !== gpsRequest.current) return
      setGps(null)
      setGpsPending(false)
      setGpsMessage(error.code === error.PERMISSION_DENIED
        ? 'Quyền truy cập vị trí bị từ chối. Đang dùng mẫu Hà Nội.'
        : 'Không lấy được vị trí GPS. Đang dùng mẫu Hà Nội.')
    }, { timeout: 8000 })
  }

  function reset() {
    gpsRequest.current += 1
    setGps(null)
    setGpsPending(false)
    setGpsMessage('')
    setConfirmed(null)
    setEditing(null)
    setCamera({ ...samples.hcm_target })
  }

  return (
    <main>
      <h1>GeoGuard</h1>
      <p>{samples.hcm_target.label}</p>
      {sampleError && <p role="status">{sampleError}</p>}
      <div className="actions">
        <button type="button" onClick={getGps} disabled={gpsPending}>
          {gpsPending ? 'Đang lấy vị trí…' : 'Dùng vị trí GPS'}
        </button>
        <button type="button" onClick={() => setCamera({ ...device })}>Xem điểm thiết bị</button>
        <button type="button" onClick={() => setCamera({ ...(draft ?? target) })}>Xem ghim mô phỏng</button>
      </div>
      {gpsMessage && <p role="status">{gpsMessage}</p>}
      <p>{deviceLabel} ({device.latitude.toFixed(5)}, {device.longitude.toFixed(5)})</p>
      <GeoSimulator
        input={input}
        onInput={setEditing}
        onSelect={(point) => { setEditing(coordinateInput(point)); setCamera(point) }}
        onConfirm={() => {
          if (!draft) return
          setConfirmed(draft)
          setEditing(null)
          setCamera(draft)
        }}
        onReset={reset}
      />
      <p>Bấm lên bản đồ hoặc kéo ghim xanh để chỉnh tâm vùng.</p>
      <MapView
        device={device}
        deviceLabel={deviceLabel}
        target={target}
        draft={draft ?? target}
        focus={camera ?? samples.hcm_target}
        onPick={(point) => setEditing(coordinateInput(point))}
      />
      <p role="status">
        Tâm vùng 100 m đã xác nhận ({target.latitude.toFixed(5)}, {target.longitude.toFixed(5)})
        {changed && ' · Ghim đang chỉnh chưa được xác nhận.'}
      </p>
      <AttendanceDemo
        device={device}
        target={target}
        onResult={(result) => setResults((current) => [result, ...current])}
      />
      <ResultTable results={results} />
    </main>
  )
}
