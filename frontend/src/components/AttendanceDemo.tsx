import { useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { ClipboardCheck } from 'lucide-react'
import { latLng } from 'leaflet'
import { API, formatPoint, GEOFENCE_RADIUS } from '../location'
import type { BrowserPosition, Coordinates, EvaluationResult, GeoIPProfile } from '../types'
import './verification.css'

type AttendanceDemoProps = {
  device: Coordinates | null
  real: BrowserPosition | null
  sessionId: string | null
  target: Coordinates | null
  accuracy: string
  onAccuracy: (value: string) => void
  profile: string
  onProfile: (value: string) => void
  busy: boolean
  onResult: () => void
}

const disabledGeoIP = { id: 'none', label: 'Không dùng GeoIP' }

export function AttendanceDemo({
  device, real, sessionId, target, accuracy, onAccuracy, profile, onProfile, busy, onResult,
}: AttendanceDemoProps) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [profileError, setProfileError] = useState(false)
  const [profiles, setProfiles] = useState<GeoIPProfile[]>([disabledGeoIP])
  const [result, setResult] = useState<{
    accuracy: string; profile: string; evaluation: EvaluationResult
  } | null>(null)
  const request = useRef<AbortController | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    axios.get<GeoIPProfile[]>(`${API}/api/geoip/profiles`, {
      timeout: 5000, signal: controller.signal,
    }).then(({ data }) => setProfiles(data)).catch(() => {
      if (!controller.signal.aborted) setProfileError(true)
    })
    return () => controller.abort()
  }, [])
  useEffect(() => () => request.current?.abort(), [])

  async function evaluate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!device || !target || busy || pending) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setError('')
    setResult(null)
    try {
      const { data } = await axios.post<EvaluationResult>(`${API}/api/verify`, {
        target,
        ...(sessionId ? { session_id: sessionId } : {
          device: real?.coordinates,
          observed_at: real ? new Date(real.observedAt).toISOString() : undefined,
        }),
        accuracy_m: accuracy.trim() ? Number(accuracy) : null,
        geoip_profile_id: profile,
      }, { timeout: 5000, signal: controller.signal })
      if (!controller.signal.aborted) {
        setResult({ accuracy, profile, evaluation: data })
        onResult()
      }
    } catch (failure) {
      if (controller.signal.aborted) return
      const detail = axios.isAxiosError(failure) ? failure.response?.data?.detail : undefined
      setError(typeof detail === 'string' ? detail : 'Không thể đánh giá vị trí. Hãy kiểm tra kết nối backend.')
    } finally {
      if (!controller.signal.aborted) setPending(false)
    }
  }

  const distance = device && target
    ? latLng(device.latitude, device.longitude).distanceTo(latLng(target.latitude, target.longitude))
    : null
  const current = !busy && result?.accuracy === accuracy && result.profile === profile ? result.evaluation : null

  return (
    <section className="panel-card" aria-labelledby="attendance-title">
      <div className="card-heading">
        <span className="feature-icon attendance"><ClipboardCheck aria-hidden="true" /></span>
        <h2 id="attendance-title">Điểm danh thử nghiệm</h2>
      </div>
      <dl className="attendance-data" aria-live="polite">
        <dt>Tâm vùng điểm danh (R = {GEOFENCE_RADIUS} m)</dt>
        <dd>{target ? formatPoint(target) : 'Chưa chọn tâm vùng'}</dd>
        <dt>Tọa độ nhận được</dt>
        <dd>{device ? formatPoint(device) : 'Đang chờ vị trí mới...'}</dd>
        <dt>Nguồn dữ liệu</dt>
        <dd>{device ? sessionId ? 'Mô phỏng' : 'Thiết bị thật' : 'Chưa có'}</dd>
        <dt>Khoảng cách đến tâm vùng</dt>
        <dd>{distance === null ? 'Chưa tính được' : `${distance.toFixed(1)} m`}</dd>
      </dl>
      <form className="verify-form" onSubmit={evaluate}>
        <label>
          Sai số ước tính a (m)
          <input type="number" min="0" step="any" value={accuracy} aria-describedby="accuracy-hint"
            onChange={(event) => onAccuracy(event.target.value)} />
        </label>
        <p id="accuracy-hint" className="hint">Sai số giả định. Có thể để trống để thử trường hợp thiếu sai số.</p>
        <label>
          GeoIP mẫu
          <select value={profile} onChange={(event) => onProfile(event.target.value)}>
            {profiles.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        {profileError && <p className="notice" role="alert">Không tải được danh sách hồ sơ GeoIP mẫu.</p>}
        <button className="button primary" type="submit" disabled={pending || busy || !device || !target}>
          {pending ? 'Đang đánh giá…' : 'Thực hiện điểm danh / Đánh giá'}
        </button>
      </form>
      {current && <>
        <div className="verification-result" data-status={current.status} role="status">
          <strong>{current.status}</strong>
          <p>{current.reason}</p>
        </div>
        {current.geoip_warning && <p className="geoip-warning" role="status">{current.geoip_warning}</p>}
      </>}
      {error && <p className="notice" role="alert">{error}</p>}
    </section>
  )
}
