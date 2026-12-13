import { useEffect, useRef, useState } from 'react'
import axios from 'axios'
import { latLng } from 'leaflet'
import { API, formatPoint, GEOFENCE_RADIUS } from '../location'
import type { Coordinates, EvaluationResult } from '../types'

type AttendanceDemoProps = {
  device: Coordinates | null
  target: Coordinates | null
  source: string | null
  onResult: (result: EvaluationResult) => void
}

export function AttendanceDemo({ device, target, source, onResult }: AttendanceDemoProps) {
  const [accuracy, setAccuracy] = useState('10')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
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
      if (!controller.signal.aborted) onResult(data)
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
    <section aria-labelledby="attendance-title">
      <h2 id="attendance-title">Trang điểm danh thử nghiệm</h2>
      <dl aria-live="polite">
        <dt>Tâm vùng điểm danh (R = {GEOFENCE_RADIUS} m)</dt>
        <dd>{target ? formatPoint(target) : 'Chưa chọn tâm vùng'}</dd>
        <dt>Tọa độ nhận được</dt>
        <dd>{device ? formatPoint(device) : 'Đang chờ vị trí mới...'}</dd>
        <dt>Nguồn dữ liệu</dt>
        <dd>{source ?? 'Chưa có'}</dd>
        <dt>Khoảng cách đến tâm vùng</dt>
        <dd>{distance === null ? 'Chưa tính được' : `${distance.toFixed(1)} m`}</dd>
      </dl>
      <form onSubmit={evaluate}>
        <label>
          Sai số (m)
          <input type="number" required min="0" step="any" value={accuracy}
            onChange={(event) => setAccuracy(event.target.value)} />
        </label>
        <button type="submit" disabled={pending || !device || !target}>
          {pending ? 'Đang đánh giá…' : 'Đánh giá'}
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
