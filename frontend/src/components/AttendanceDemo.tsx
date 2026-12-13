import { useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { ClipboardCheck } from 'lucide-react'
import { latLng } from 'leaflet'
import { API, formatPoint, GEOFENCE_RADIUS } from '../location'
import type { Coordinates, EvaluationResult } from '../types'

type AttendanceDemoProps = {
  device: Coordinates | null
  target: Coordinates | null
  source: string | null
  accuracy: string
  onAccuracy: (value: string) => void
  onResult: (result: EvaluationResult) => void
}

export function AttendanceDemo({ device, target, source, accuracy, onAccuracy, onResult }: AttendanceDemoProps) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<{ accuracy: string; evaluation: EvaluationResult } | null>(null)
  const request = useRef<AbortController | null>(null)

  useEffect(() => () => request.current?.abort(), [])

  async function evaluate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!device || !target || pending) return
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    setError('')
    try {
      const { data } = await axios.post<EvaluationResult>(`${API}/evaluate`, {
        device,
        target,
        accuracy_m: Number(accuracy),
      }, { timeout: 5000, signal: controller.signal })
      if (!controller.signal.aborted) {
        setResult({ accuracy, evaluation: data })
        onResult(data)
      }
    } catch {
      if (!controller.signal.aborted) setError('Không thể đánh giá vị trí. Hãy kiểm tra kết nối đến backend.')
    } finally {
      if (!controller.signal.aborted) setPending(false)
    }
  }

  const distance = device && target
    ? latLng(device.latitude, device.longitude).distanceTo(latLng(target.latitude, target.longitude))
    : null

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
        <dd>{source ?? 'Chưa có'}</dd>
        <dt>Khoảng cách đến tâm vùng</dt>
        <dd>{distance === null ? 'Chưa tính được' : `${distance.toFixed(1)} m`}</dd>
      </dl>
      <form className="accuracy-row" onSubmit={evaluate}>
        <label>
          Sai số ước tính a (m)
          <input type="number" required min="0" step="any" value={accuracy}
            onChange={(event) => onAccuracy(event.target.value)} />
        </label>
        <button className="button primary" type="submit" disabled={pending || !device || !target}>
          {pending ? 'Đang đánh giá…' : 'Đánh giá'}
        </button>
      </form>
      {result && result.accuracy === accuracy && <p className="evaluation-status" role="status">
        {result.evaluation.status}
      </p>}
      {error && <p className="notice" role="alert">{error}</p>}
    </section>
  )
}
