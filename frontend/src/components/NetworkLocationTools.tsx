import { useState } from 'react'
import { Globe2, MapPin, Search } from 'lucide-react'
import type { AxiosInstance } from 'axios'
import type { Coordinates } from '../types'
import type { IPInspection, Place } from '../networkTypes'
import { networkError } from '../networkApi'

export function NetworkLocationTools({ api, pickedPoint, onInspect, onPlace }: {
  api: AxiosInstance
  pickedPoint: Coordinates | null
  onInspect: (value: Coordinates) => void
  onPlace: (point: Coordinates, country: string | null) => void
}) {
  const [ip, setIP] = useState('')
  const [lookup, setLookup] = useState<IPInspection | null>(null)
  const [showIP, setShowIP] = useState(false)
  const [query, setQuery] = useState('')
  const [places, setPlaces] = useState<Place[]>([])
  const [edit, setEdit] = useState<{ pickedPoint: Coordinates | null; lat: string; lon: string } | null>(null)
  const lat = edit?.pickedPoint === pickedPoint ? edit.lat : pickedPoint?.latitude.toFixed(6) ?? ''
  const lon = edit?.pickedPoint === pickedPoint ? edit.lon : pickedPoint?.longitude.toFixed(6) ?? ''
  const [reverse, setReverse] = useState<Place | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  async function action(name: string, run: () => Promise<void>) {
    setBusy(name)
    setError('')
    try { await run() } catch (failure) { setError(networkError(failure)) } finally { setBusy('') }
  }

  return <div className="network-grid">
    <section className="net-card">
      <h3><Globe2 /> Tra cứu Public IP / ASN</h3>
      <form onSubmit={(event) => { event.preventDefault(); void action('ip', async () => {
        const { data } = await api.post<IPInspection>('/location/ip', { ip: ip.trim() || null })
        setLookup(data); setShowIP(false); onInspect(data.coordinates)
      }) }}>
        <label>Địa chỉ IP công cộng
          <input value={ip} onChange={(event) => setIP(event.target.value)} placeholder="Bỏ trống để tra IP backend" />
        </label>
        <button className="net-button primary" disabled={Boolean(busy)}>{busy === 'ip' ? 'Đang tra cứu…' : 'Tra cứu IP'}</button>
      </form>
      {lookup && <dl className="net-details">
        <div><dt>Public IP</dt><dd>{showIP ? lookup.public_ip : '••••••••'}
          <button type="button" className="net-text-button" onClick={() => setShowIP(!showIP)}>{showIP ? 'Ẩn' : 'Hiện'}</button></dd></div>
        <div><dt>Nguồn</dt><dd>{lookup.source}</dd></div>
        <div><dt>Vị trí</dt><dd>{[lookup.city, lookup.region, lookup.country].filter(Boolean).join(', ') || 'Chưa có'}</dd></div>
        <div><dt>ISP / tổ chức</dt><dd>{lookup.isp || lookup.organization || 'Chưa có'}</dd></div>
        <div><dt>ASN</dt><dd>{lookup.asn !== null ? `AS${lookup.asn}` : 'Chưa có'}</dd></div>
        <div><dt>Phân loại IP</dt><dd>{lookup.classification}</dd></div>
        <div><dt>Bằng chứng</dt><dd>{lookup.classification_evidence}</dd></div>
      </dl>}
      <p className="net-hint">GeoIP là ước tính. Gói dữ liệu miễn phí có thể chưa cung cấp thông tin phân loại VPN/datacenter.</p>
    </section>
    <section className="net-card">
      <h3><Search /> Tìm địa danh toàn cầu</h3>
      <form onSubmit={(event) => { event.preventDefault(); void action('search', async () => {
        const { data } = await api.get<Place[]>('/location/search', { params: { q: query.trim() } })
        setPlaces(data)
      }) }}>
        <label>Tên khu vực<input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Tokyo, Singapore…" required /></label>
        <button className="net-button primary" disabled={!query.trim() || Boolean(busy)}>Tìm địa danh</button>
      </form>
      <div className="net-place-list">{places.map((place, index) => <button key={index} type="button" className="net-button secondary"
        onClick={() => onPlace({ latitude: place.lat, longitude: place.lon }, place.country_code)}>{place.display_name}</button>)}</div>
      <h3><MapPin /> Tọa độ → địa danh</h3>
      <form onSubmit={(event) => { event.preventDefault(); void action('reverse', async () => {
        const { data } = await api.get<Place>('/location/reverse', { params: { lat, lon } })
        setReverse(data); onPlace({ latitude: data.lat, longitude: data.lon }, data.country_code)
      }) }}>
        <div className="net-inline">
          <label>Vĩ độ<input type="number" min="-90" max="90" step="any" required value={lat} onChange={(event) => setEdit({ pickedPoint, lat: event.target.value, lon })} /></label>
          <label>Kinh độ<input type="number" min="-180" max="180" step="any" required value={lon} onChange={(event) => setEdit({ pickedPoint, lat, lon: event.target.value })} /></label>
        </div>
        <button className="net-button secondary" disabled={Boolean(busy)}>Tra ngược địa danh</button>
      </form>
      {reverse && <p>{reverse.display_name}</p>}
      <p className="net-hint">Bấm một điểm trên bản đồ để điền tọa độ. Dữ liệu địa danh từ OpenStreetMap/Nominatim.</p>
    </section>
    {error && <p className="net-error" role="alert">{error}</p>}
  </div>
}
