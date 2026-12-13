import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import axios from 'axios'
import type { Coordinates, CoordinateInput } from '../types'

type Suggestion = { display_name: string; lat: number; lon: number }

type GeoSimulatorProps = {
  input: CoordinateInput
  onInput: (input: CoordinateInput) => void
  onSelect: (point: Coordinates) => void
  onConfirm: () => void
  onReset: () => void
}

export function GeoSimulator({ input, onInput, onSelect, onConfirm, onReset }: GeoSimulatorProps) {
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState<Suggestion[]>([])
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const searchId = useRef(0)

  function clearSearch() {
    searchId.current += 1
    setSuggestions([])
    setPending(false)
    setError('')
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const address = query.trim()
    if (!address || pending) return
    const requestId = ++searchId.current
    setPending(true)
    setError('')
    setSuggestions([])
    try {
      const { data } = await axios.get<Suggestion[]>('http://127.0.0.1:8000/api/geocode', {
        params: { q: address },
        timeout: 8000,
      })
      if (requestId === searchId.current) setSuggestions(data)
    } catch (err) {
      if (requestId !== searchId.current) return
      const detail = axios.isAxiosError<{ detail?: string }>(err) ? err.response?.data.detail : undefined
      setError(detail ?? 'Không kết nối được API tìm địa chỉ.')
    } finally {
      if (requestId === searchId.current) setPending(false)
    }
  }

  return (
    <section aria-label="Chỉnh tâm vùng kiểm thử">
      <form onSubmit={search} className="geocode-search">
        <label htmlFor="address">Địa chỉ</label>
        <input id="address" type="search" required value={query} onChange={(event) => {
          setQuery(event.currentTarget.value)
          clearSearch()
        }} placeholder="139 Cao Đạt, Quận 5, TP.HCM" />
        <button type="submit" disabled={pending || !query.trim()}>
          {pending ? 'Đang tìm…' : 'Tìm địa chỉ'}
        </button>
      </form>
      {error && <p role="alert">{error} Hãy bấm lên bản đồ, kéo ghim hoặc nhập tọa độ thủ công.</p>}
      {suggestions.length > 0 && (
        <ul className="suggestions" aria-label="Địa chỉ gợi ý">
          {suggestions.map((result, index) => (
            <li key={index}>
              <button type="button" onClick={() => {
                setQuery(result.display_name)
                clearSearch()
                onSelect({ latitude: result.lat, longitude: result.lon })
              }}>{result.display_name}</button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(event) => { event.preventDefault(); onConfirm() }}>
        <label>
          Latitude
          <input required type="number" min="-90" max="90" step="any" value={input.latitude}
            onChange={(event) => onInput({ ...input, latitude: event.currentTarget.value })} />
        </label>
        <label>
          Longitude
          <input required type="number" min="-180" max="180" step="any" value={input.longitude}
            onChange={(event) => onInput({ ...input, longitude: event.currentTarget.value })} />
        </label>
        <button type="submit">Xác nhận tâm vùng</button>
        <button type="button" onClick={() => {
          setQuery('')
          clearSearch()
          onReset()
        }}>{'Đặt lại mẫu Hà Nội -> 139 Cao Đạt'}</button>
      </form>
    </section>
  )
}