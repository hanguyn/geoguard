import { useEffect, useState } from 'react'
import { LocateFixed, Navigation } from 'lucide-react'
import type { BrowserPosition, CoordinateInput, Coordinates } from '../types'
import { coordinateInput, formatPoint, readCoordinates } from '../location'
import { CoordinateFields } from './CoordinateFields'

const samples = [
  { label: 'Mẫu Hà Nội', point: { latitude: 21.0285, longitude: 105.8542 } },
  { label: 'Mẫu Quận 5 TP.HCM', point: { latitude: 10.754, longitude: 106.667 } },
  { label: 'Mẫu Thủ Đức', point: { latitude: 10.8506, longitude: 106.7717 } },
]

export type DevicePoint = { point: Coordinates; label: string }

export function DeviceLocation({ device, onDevice, onReal }: {
  device: DevicePoint | null
  onDevice: (device: DevicePoint, explicit?: boolean) => void
  onReal: (point: BrowserPosition | null) => void
}) {
  const [request, setRequest] = useState(0)
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [edit, setEdit] = useState<{ device: DevicePoint | null; input: CoordinateInput } | null>(null)
  const input = edit && edit.device === device ? edit.input : coordinateInput(device?.point)

  useEffect(() => {
    let cancelled = false
    function fail(message: string) {
      if (cancelled) return
      onReal(null)
      setPending(false)
      setError(message)
    }
    const geolocation = navigator.geolocation
    if (!geolocation) {
      queueMicrotask(() => fail('Trình duyệt không thể truy cập vị trí. Hãy nhập tọa độ hoặc chọn dữ liệu mẫu.'))
    } else {
      function receive({ coords, timestamp }: GeolocationPosition) {
        if (cancelled) return
        const point = { latitude: coords.latitude, longitude: coords.longitude }
        onReal({ coordinates: point, observedAt: timestamp })
        onDevice({ point, label: 'Vị trí thực tế từ trình duyệt' }, request > 0)
        setPending(false)
      }

      function locate(retry = false) {
        geolocation.getCurrentPosition(receive, (failure) => {
          if (cancelled) return
          if (failure.code === failure.PERMISSION_DENIED) {
            fail('Quyền vị trí bị từ chối. Hãy cho phép Vị trí cho localhost trong trình duyệt, rồi thử lại.')
            return
          }
          if (!retry && (failure.code === failure.TIMEOUT || failure.code === failure.POSITION_UNAVAILABLE)) {
            locate(true)
            return
          }
          const reason = failure.code === failure.TIMEOUT
            ? 'Trình duyệt chờ quá lâu để lấy vị trí.'
            : 'Trình duyệt hiện không xác định được vị trí.'
          fail(`${reason} Bạn có thể thử lại, nhập tọa độ hoặc chọn dữ liệu mẫu.`)
        }, { timeout: retry ? 20000 : 10000, maximumAge: 60000 })
      }

      locate()
    }
    return () => { cancelled = true }
  }, [request, onDevice, onReal])

  return (
    <section className="panel-card" aria-labelledby="device-title">
      <div className="card-heading">
        <span className="feature-icon device"><LocateFixed aria-hidden="true" /></span>
        <h2 id="device-title">Vị trí thiết bị</h2>
      </div>
      <div className="device-readout" aria-live="polite">
        <span>{device?.label ?? 'Chưa có tọa độ thiết bị'}</span>
        {device && <strong>{formatPoint(device.point)}</strong>}
      </div>
      <button className="button primary gps-button" type="button" disabled={pending} onClick={() => {
        setPending(true)
        setError('')
        setRequest((value) => value + 1)
      }}><Navigation aria-hidden="true" />{pending ? 'Đang lấy vị trí…' : 'Lấy GPS trình duyệt'}</button>
      {error && <p className="notice" role="alert">{error}</p>}
      <label className="sample-select">
        Dữ liệu mẫu
        <select value={samples.some(({ label }) => label === device?.label) ? device?.label : ''}
          onChange={(event) => {
            const sample = samples.find(({ label }) => label === event.currentTarget.value)
            if (sample) onDevice(sample)
          }}>
          <option value="" disabled>Chọn dữ liệu mẫu</option>
          {samples.map(({ label }) => <option key={label}>{label}</option>)}
        </select>
      </label>
      <form className="coordinate-row" onSubmit={(event) => {
        event.preventDefault()
        const point = readCoordinates(input)
        if (point) onDevice({ point, label: 'Tọa độ thiết bị nhập tay' })
      }}>
        <CoordinateFields input={input} onInput={(value) => setEdit({ device, input: value })} />
        <button className="button secondary" type="submit">Áp dụng</button>
      </form>
    </section>
  )
}
