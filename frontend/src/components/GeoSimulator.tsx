import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import axios from 'axios'
import { API, coordinateInput, readCoordinates } from '../location'
import type { Coordinates, CoordinateInput } from '../types'
import { CoordinateFields } from './CoordinateFields'

type Suggestion = { display_name: string; lat: number; lon: number }

export function PointEditor({ title, point, onSelect }: {
  title: string
  point: Coordinates | null
  onSelect: (point: Coordinates) => void
}) {
  const addressId = useId()
  const [query, setQuery] = useState('')
  const [suggestions, setSuggestions] = useState<Suggestion[]>([])
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [edit, setEdit] = useState<{ point: Coordinates | null; input: CoordinateInput } | null>(null)
  const request = useRef<AbortController | null>(null)
  const input = edit && edit.point === point ? edit.input : coordinateInput(point)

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
    <fieldset>
      <legend>{title}</legend>
      <form onSubmit={search} className="geocode-search">
        <label htmlFor={addressId}>Địa chỉ</label>
        <input id={addressId} type="search" required value={query} onChange={(event) => {
          setQuery(event.currentTarget.value)
          clearSearch()
        }} placeholder="Nhập địa chỉ cần tìm" />
        <button type="submit" disabled={pending || !query.trim()}>
          {pending ? 'Đang tìm…' : 'Tìm địa chỉ'}
        </button>
      </form>
      {error && <p role="alert">{error} Bạn có thể chọn trên bản đồ hoặc nhập tọa độ.</p>}
      {suggestions.length > 0 && (
        <ul className="suggestions" aria-label="Địa chỉ gợi ý">
          {suggestions.map((result) => (
            <li key={`${result.display_name}:${result.lat}:${result.lon}`}>
              <button type="button" onClick={() => {
                setQuery(result.display_name)
                clearSearch()
                onSelect({ latitude: result.lat, longitude: result.lon })
              }}>{result.display_name}</button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={(event) => {
        event.preventDefault()
        const coordinates = readCoordinates(input)
        if (coordinates) onSelect(coordinates)
      }}>
        <CoordinateFields input={input} onInput={(value) => setEdit({ point, input: value })} />
        <button type="submit">Áp dụng tọa độ</button>
      </form>
    </fieldset>
  )
}

export function GeoSimulator({ active, ready, action, canStart, onAction }: {
  active: boolean
  ready: boolean
  action: 'start' | 'stop' | null
  canStart: boolean
  onAction: (action: 'start' | 'stop') => void
}) {
  return (
    <fieldset>
      <legend>Phiên mô phỏng</legend>
      <div className="actions">
        <span className="session-badge" data-active={active} role="status">
          {action === 'stop' ? 'Đang dừng…' : action === 'start' ? 'Đang bắt đầu…'
            : !ready ? 'Chưa đồng bộ' : active ? 'Đang mô phỏng' : 'Đã dừng'}
        </span>
        <button type="button" disabled={!ready || active || !canStart || action !== null}
          onClick={() => onAction('start')}>Bắt đầu mô phỏng</button>
        <button type="button" disabled={!active || action !== null}
          onClick={() => onAction('stop')}>Dừng mô phỏng</button>
      </div>
    </fieldset>
  )
}
