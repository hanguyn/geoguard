import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import axios from 'axios'
import { Crosshair, MapPin, Search } from 'lucide-react'
import { API, coordinateInput, readCoordinates } from '../location'
import type { Coordinates, CoordinateInput } from '../types'
import { CoordinateFields } from './CoordinateFields'

type Suggestion = { display_name: string; lat: number; lon: number }

export function PointEditor({ kind, point, onSelect }: {
  kind: 'target' | 'simulation'
  point: Coordinates | null
  onSelect: (point: Coordinates) => void
}) {
  const addressId = useId()
  const headingId = useId()
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState<Suggestion[]>([])
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [edit, setEdit] = useState<{ point: Coordinates | null; input: CoordinateInput } | null>(null)
  const request = useRef<AbortController | null>(null)
  const input = edit && edit.point === point ? edit.input : coordinateInput(point)
  const Icon = kind === 'target' ? Crosshair : MapPin

  useEffect(() => () => request.current?.abort(), [])

  function clearSearch() {
    request.current?.abort()
    setSuggestions([])
    setPending(false)
    setError('')
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const address = query.trim()
    if (!address || pending) return
    clearSearch()
    const controller = new AbortController()
    request.current = controller
    setPending(true)
    try {
      const { data } = await axios.get<Suggestion[]>(`${API}/api/geocode`, {
        params: { q: address }, timeout: 8000, signal: controller.signal,
      })
      if (!controller.signal.aborted) {
        setSuggestions(data)
        if (!data.length) setError('Không tìm thấy địa chỉ.')
      }
    } catch (err) {
      if (controller.signal.aborted) return
      const detail = axios.isAxiosError<{ detail?: string }>(err) ? err.response?.data.detail : undefined
      setError(detail ?? 'Không kết nối được API tìm địa chỉ.')
    } finally {
      if (!controller.signal.aborted) setPending(false)
    }
  }

  return (
    <section className="panel-card" aria-labelledby={headingId}>
      <div className="card-heading">
        <span className={`feature-icon ${kind}`}><Icon aria-hidden="true" /></span>
        <h2 id={headingId}>{kind === 'target' ? 'Tâm vùng kiểm thử' : 'Điểm mô phỏng'}</h2>
        {kind === 'target' && <span className="radius-tag">R = 100 m</span>}
      </div>
      <form onSubmit={search}>
        <label htmlFor={addressId}>Địa chỉ</label>
        <div className="search-row">
          <div className="search-field">
            <Search aria-hidden="true" />
            <input id={addressId} type="search" required value={query} onChange={(event) => {
              setQuery(event.currentTarget.value)
              clearSearch()
            }} placeholder="Nhập địa chỉ cần tìm" />
          </div>
          <button className="button secondary" type="submit" aria-label="Tìm địa chỉ"
            disabled={pending || !query.trim()}>{pending ? 'Đang tìm…' : 'Tìm'}</button>
        </div>
      </form>
      {error && <p className="notice" role="alert">{error} Bạn có thể chọn trên bản đồ hoặc nhập tọa độ.</p>}
      {suggestions.length > 0 && (
        <ul className="suggestions" aria-label="Địa chỉ gợi ý">
          {suggestions.map((result) => (
            <li key={`${result.display_name}:${result.lat}:${result.lon}`}>
              <button type="button" onClick={() => {
                setQuery(result.display_name)
                clearSearch()
                onSelect({ latitude: result.lat, longitude: result.lon })
              }}><MapPin aria-hidden="true" />{result.display_name}</button>
            </li>
          ))}
        </ul>
      )}
      <form className="coordinate-row" onSubmit={(event) => {
        event.preventDefault()
        const coordinates = readCoordinates(input)
        if (coordinates) onSelect(coordinates)
      }}>
        <CoordinateFields input={input} onInput={(value) => setEdit({ point, input: value })} />
        <button className="button secondary" type="submit">Áp dụng</button>
      </form>
      <p className="hint">Đặt điểm bằng thanh công cụ trên bản đồ hoặc kéo ghim để chỉnh.</p>
    </section>
  )
}
