import { useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { ClipboardCheck, RefreshCw } from 'lucide-react'
import { latLng } from 'leaflet'
import { API, formatPoint, GEOFENCE_RADIUS } from '../location'
import type { Coordinates, EvaluationResult, GeoIPProfile } from '../types'
import './verification.css'

const disabledGeoIP = { id: 'none', label: 'Không dùng GeoIP' }

export function AttendanceDemo({
  device, draft, sessionId, target, observedAt, accuracy, onAccuracy, profile, onProfile,
  busy, ready, result, onVerify, onStart,
}: {
  device: Coordinates | null
  draft: Coordinates | null
  sessionId: string | null
  target: Coordinates | null
  observedAt: string | null
  accuracy: string
  onAccuracy: (value: string) => void
  profile: string
  onProfile: (value: string) => void
  busy: boolean
  ready: boolean
  result: EvaluationResult | null
  onVerify: () => void
  onStart: () => void
}) {
  const [profiles, setProfiles] = useState<GeoIPProfile[]>([disabledGeoIP])
  const [profileError, setProfileError] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const resultRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const controller = new AbortController()
    axios.get<GeoIPProfile[]>(`${API}/api/geoip/profiles`, {
      timeout: 5000, signal: controller.signal,
    }).then(({ data }) => setProfiles(data)).catch(() => {
      if (!controller.signal.aborted) setProfileError(true)
    })
    return () => controller.abort()
  }, [])
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  useEffect(() => {
    if (result) resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [result])

  const age = observedAt ? Math.max(0, Math.floor((now - Date.parse(observedAt)) / 1000)) : null
  const distance = device && target
    ? latLng(device.latitude, device.longitude).distanceTo(latLng(target.latitude, target.longitude)) : null
  const changed = sessionId && draft && device &&
    (draft.latitude !== device.latitude || draft.longitude !== device.longitude)

  return (
    <section className="panel-card" aria-labelledby="attendance-title">
      <div className="card-heading">
        <span className="feature-icon attendance"><ClipboardCheck aria-hidden="true" /></span>
        <h2 id="attendance-title">3. Đánh giá điểm danh</h2>
      </div>
      <div className="live-summary">
        <div><span>Vị trí có hiệu lực</span><strong>{device ? sessionId ? 'Mô phỏng' : 'Thiết bị thật' : 'Đang chờ vị trí mới...'}</strong></div>
        <div><span>Khoảng cách</span><strong>{distance === null ? '—' : `${distance.toFixed(1)} m`}</strong></div>
      </div>
      {device && <p className="hint">Tọa độ nhận được {formatPoint(device)}</p>}
      {age !== null && <p className={age > 60 ? 'notice' : 'hint'} aria-live="off">
        {age > 60 ? `Dữ liệu đã hết hạn (${age}s). Chạy lại ca để có vị trí mới.` : `Tuổi dữ liệu: ${age}s / 60s`}
      </p>}
      {changed && <p className="notice">Điểm vừa chọn chưa có hiệu lực. Chạy &amp; đánh giá để áp dụng.</p>}
      <form className="verify-form" onSubmit={(event) => { event.preventDefault(); onVerify() }}>
        <label>Sai số giả định a (m)
          <input type="number" min="0" step="any" value={accuracy} onChange={(event) => onAccuracy(event.target.value)} />
        </label>
        <p className="hint">Để trống để thử trường hợp thiếu sai số.</p>
        <label>GeoIP mẫu
          <select value={profile} onChange={(event) => onProfile(event.target.value)}>
            {profiles.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        {profileError && <p className="notice" role="alert">Không tải được hồ sơ GeoIP mẫu.</p>}
        <div className="workflow-actions advanced-actions">
          <button type="button" className="button secondary" disabled={!ready || busy || !draft} onClick={onStart}>
            <RefreshCw aria-hidden="true" />{sessionId ? 'Làm mới phiên' : 'Chỉ bắt đầu phiên'}
          </button>
          <button type="submit" className="button secondary" disabled={!ready || busy || !device || !target}>
            Chỉ đánh giá vị trí hiện tại
          </button>
        </div>
      </form>
      {result && <div ref={resultRef}>
        <div className="verification-result" data-status={result.status} role="status">
          <strong>{result.status} · {result.distance_m.toFixed(1)} m / {GEOFENCE_RADIUS} m</strong>
          <p>{result.reason}</p>
        </div>
        {result.geoip_warning && <p className="geoip-warning" role="status">{result.geoip_warning}</p>}
      </div>}
    </section>
  )
}
