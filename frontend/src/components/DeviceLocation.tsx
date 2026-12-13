import { useEffect, useState } from 'react'
import type { Coordinates } from '../types'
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
  onDevice: (device: DevicePoint) => void
  onReal: (point: Coordinates | null) => void
}) {
  const [request, setRequest] = useState(0)
  const [pending, setPending] = useState(true)
  const [error, setError] = useState('')
  const [input, setInput] = useState(() => coordinateInput(device?.point))

  useEffect(() => {
    let cancelled = false
    function fail(message: string) {
      if (cancelled) return
      onReal(null)
      setPending(false)
      setError(message)
    }
    if (!navigator.geolocation) {
      queueMicrotask(() => fail('Trình duyệt không thể truy cập vị trí. Hãy nhập tọa độ hoặc chọn dữ liệu mẫu.'))
    } else {
      navigator.geolocation.getCurrentPosition(({ coords }) => {
        if (cancelled) return
        const point = { latitude: coords.latitude, longitude: coords.longitude }
        onReal(point)
        onDevice({ point, label: 'Vị trí thực tế từ trình duyệt' })
        setInput(coordinateInput(point))
        setPending(false)
      }, (failure) => {
        const reason = failure.code === failure.PERMISSION_DENIED
          ? 'Quyền truy cập vị trí bị từ chối.' : 'Không lấy được vị trí GPS.'
        fail(`${reason} Hãy nhập tọa độ hoặc chọn dữ liệu mẫu.`)
      }, { timeout: 8000, maximumAge: 0 })
    }
    return () => { cancelled = true }
  }, [request, onDevice, onReal])

  return <fieldset>
    <legend>Vị trí thiết bị (Điểm gốc)</legend>
    <button type="button" disabled={pending} onClick={() => {
      setPending(true)
      setError('')
      setRequest((value) => value + 1)
    }}>{pending ? 'Đang lấy vị trí…' : 'Lấy vị trí thực tế'}</button>
    {error && <p role="alert">{error}</p>}
    <p>{device ? `${device.label} ${formatPoint(device.point)}` : 'Chưa có tọa độ thiết bị.'}</p>
    <form onSubmit={(event) => {
      event.preventDefault()
      const point = readCoordinates(input)
      if (point) onDevice({ point, label: 'Tọa độ thiết bị nhập tay' })
    }}>
      <CoordinateFields input={input} onInput={setInput} />
      <button type="submit">Dùng tọa độ nhập tay</button>
      <label>
        Dữ liệu mẫu <select value="" onChange={(event) => {
          const sample = samples.find(({ label }) => label === event.currentTarget.value)
          if (!sample) return
          setInput(coordinateInput(sample.point))
          onDevice(sample)
        }}>
          <option value="">Chọn mẫu</option>
          {samples.map(({ label }) => <option key={label}>{label}</option>)}
        </select>
      </label>
    </form>
  </fieldset>
}
