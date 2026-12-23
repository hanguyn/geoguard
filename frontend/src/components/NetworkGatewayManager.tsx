import { useState } from 'react'
import type { AxiosInstance } from 'axios'
import type { Gateway, Role } from '../networkTypes'
import { networkError } from '../networkApi'

const initial = { id: '', label: '', region: '', city: '', country_code: '', latitude: '', longitude: '', endpoint: '', public_key: '' }

export function NetworkGatewayManager({ api, gateways, role, onChange }: {
  api: AxiosInstance; gateways: Gateway[]; role: Role; onChange: () => void
}) {
  const [fields, setFields] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function register(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { id, label, region, city, country_code, latitude, longitude, endpoint, public_key } = fields
      await api.post('/gateways', {
        id: id.trim(), label: label.trim(), region: region.trim().toUpperCase(), city: city.trim() || null,
        country_code: country_code.trim().toUpperCase() || null,
        latitude: latitude.trim() ? Number(latitude) : null, longitude: longitude.trim() ? Number(longitude) : null,
        endpoint: endpoint.trim() || null, public_key: public_key.trim() || null,
      })
      setFields(initial); onChange()
    } catch (failure) { setError(networkError(failure)) } finally { setBusy(false) }
  }

  return <div className="network-grid">
    <section className="net-card">
      <h3>Danh sách Gateway</h3>
      {gateways.length === 0 && <p className="net-hint">Chưa có gateway.</p>}
      <div className="net-gateway-list">{gateways.map((gateway) =>
        <article key={gateway.id} className="net-gateway">
          <div className="net-section-head"><strong>{gateway.label}</strong><span className={`net-chip ${gateway.status}`}>{gateway.status}</span></div>
          <p>{gateway.id} · {gateway.region}{gateway.city ? ` · ${gateway.city}` : ''}</p>
          <dl className="net-details compact">
            <div><dt>Latency</dt><dd>{gateway.metrics?.latency_ms == null ? '—' : `${gateway.metrics.latency_ms} ms`}</dd></div>
            <div><dt>Packet loss</dt><dd>{gateway.metrics?.packet_loss_pct == null ? '—' : `${gateway.metrics.packet_loss_pct}%`}</dd></div>
            <div><dt>Tải</dt><dd>{gateway.metrics?.load_pct == null ? '—' : `${gateway.metrics.load_pct}%`}</dd></div>
          </dl>
          <small>{gateway.reason ?? (gateway.available ? 'Có thể kết nối' : 'Chưa đủ điều kiện kết nối')}</small>
        </article>)}</div>
    </section>
    {role === 'admin' && <section className="net-card">
      <h3>Đăng ký Gateway</h3>
      <p className="net-hint">Gateway mới được ghi nhận quản lý. Chỉ kết nối khi agent đã được cấp cấu hình và có số liệu kiểm tra thực tế.</p>
      <form onSubmit={register}>
        <div className="net-inline">
          <label>ID<input required value={fields.id} onChange={(event) => setFields({ ...fields, id: event.target.value })} placeholder="jp-01" /></label>
          <label>Tên<input required value={fields.label} onChange={(event) => setFields({ ...fields, label: event.target.value })} placeholder="Tokyo VPS" /></label>
        </div>
        <div className="net-inline">
          <label>Khu vực<input required value={fields.region} onChange={(event) => setFields({ ...fields, region: event.target.value })} placeholder="JP" /></label>
          <label>Mã quốc gia<input maxLength={2} value={fields.country_code} onChange={(event) => setFields({ ...fields, country_code: event.target.value })} placeholder="JP" /></label>
        </div>
        <label>Thành phố<input value={fields.city} onChange={(event) => setFields({ ...fields, city: event.target.value })} /></label>
        <div className="net-inline">
          <label>Vĩ độ<input type="number" min="-90" max="90" step="any" value={fields.latitude} onChange={(event) => setFields({ ...fields, latitude: event.target.value })} /></label>
          <label>Kinh độ<input type="number" min="-180" max="180" step="any" value={fields.longitude} onChange={(event) => setFields({ ...fields, longitude: event.target.value })} /></label>
        </div>
        <label>WireGuard endpoint (tùy chọn)<input value={fields.endpoint} onChange={(event) => setFields({ ...fields, endpoint: event.target.value })} placeholder="vpn.example.com:51820" /></label>
        <label>Public key (tùy chọn)<input value={fields.public_key} onChange={(event) => setFields({ ...fields, public_key: event.target.value })} /></label>
        <button className="net-button primary" disabled={busy}>Đăng ký Gateway</button>
      </form>
      {error && <p className="net-error" role="alert">{error}</p>}
    </section>}
  </div>
}
