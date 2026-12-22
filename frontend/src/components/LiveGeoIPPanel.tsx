import { useState } from 'react'
import { CheckCircle2, Eye, EyeOff, Globe2, RefreshCw } from 'lucide-react'
import { formatPoint } from '../location'
import type { LiveGeoIPLookup } from '../types'
import './live-geoip.css'

const dateFormat = new Intl.DateTimeFormat('vi-VN', {
  dateStyle: 'short',
  timeStyle: 'medium',
})

function formatTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Chưa xác định' : dateFormat.format(date)
}

function maskIp(ip: string) {
  const octets = ip.split('.')
  if (octets.length === 4 && octets.every((part) => /^\d{1,3}$/.test(part))) {
    return `${octets[0]}.${octets[1]}.•••.•••`
  }
  return '••••:••••:••••:••••'
}

export function LiveGeoIPPanel({ lookup, previous, pending, error, onLookup, onUse, selected, expired }: {
  lookup: LiveGeoIPLookup | null
  previous: LiveGeoIPLookup | null
  pending: boolean
  error: string
  onLookup: () => void
  onUse: () => void
  selected: boolean
  expired: boolean
}) {
  const [revealedId, setRevealedId] = useState<string | null>(null)
  const showIp = lookup !== null && revealedId === lookup.profile.id

  return (
    <section className="panel-card live-geoip-panel" aria-labelledby="live-geoip-title">
      <div className="card-heading">
        <span className="feature-icon live-geoip-icon"><Globe2 aria-hidden="true" /></span>
        <h2 id="live-geoip-title">Thông tin GeoIP thực tế</h2>
      </div>
      <p className="live-geoip-description">
        Tra cứu vị trí ước tính của IP công cộng mà backend/Docker đang sử dụng.
        Kết nối của trình duyệt có thể khác. GeoIP là tín hiệu bổ sung khi đánh giá vị trí.
      </p>
      <p className="live-geoip-provider">
        Mỗi lần bấm tra cứu, backend sẽ liên hệ dịch vụ ipwho.is qua HTTPS.
      </p>
      <button type="button" className="button secondary live-geoip-action" onClick={onLookup}
        disabled={pending} aria-busy={pending}>
        <RefreshCw aria-hidden="true" />{pending ? 'Đang tra cứu…' : 'Tra cứu GeoIP thực tế'}
      </button>
      {error && <p className="notice live-geoip-error" role="alert">{error}</p>}
      {lookup && <div className="live-geoip-result">
        <div className="live-geoip-ip">
          <div>
            <span className="live-geoip-label">IP công cộng</span>
            <strong className="live-geoip-ip-value">
              {showIp ? lookup.public_ip : maskIp(lookup.public_ip)}
            </strong>
          </div>
          <button type="button" className="button secondary live-geoip-reveal" aria-pressed={showIp}
            aria-label={showIp ? 'Ẩn địa chỉ IP' : 'Hiện địa chỉ IP'}
            onClick={() => setRevealedId(showIp ? null : lookup.profile.id)}>
            {showIp ? <EyeOff aria-hidden="true" /> : <Eye aria-hidden="true" />}
            {showIp ? 'Ẩn IP' : 'Hiện IP'}
          </button>
        </div>
        <dl className="live-geoip-details">
          <div>
            <dt>Thành phố / khu vực</dt>
            <dd>{[...new Set([lookup.city, lookup.region].filter(Boolean))].join(', ') || 'Chưa xác định'}</dd>
          </div>
          <div>
            <dt>Quốc gia</dt>
            <dd>{lookup.country || 'Chưa xác định'}</dd>
          </div>
          <div>
            <dt>Nhà cung cấp mạng</dt>
            <dd>{lookup.isp || 'Chưa xác định'}</dd>
          </div>
          <div>
            <dt>ASN</dt>
            <dd>{lookup.asn === null ? 'Chưa xác định' : `AS${lookup.asn}`}</dd>
          </div>
          <div>
            <dt>Tọa độ ước tính</dt>
            <dd>{lookup.profile.coordinates ? formatPoint(lookup.profile.coordinates) : 'Chưa xác định'}</dd>
          </div>
          <div>
            <dt>Tra cứu lúc</dt>
            <dd><time dateTime={lookup.retrieved_at}>{formatTime(lookup.retrieved_at)}</time></dd>
          </div>
          <div>
            <dt>Hiệu lực đến</dt>
            <dd><time dateTime={lookup.expires_at}>{formatTime(lookup.expires_at)}</time></dd>
          </div>
        </dl>
        {previous && <div className="live-geoip-change" role="status">
          <strong>{previous.public_ip === lookup.public_ip ? 'IP chưa thay đổi' : 'IP đã thay đổi'}</strong>
          <span> So với lần tra cứu lúc {formatTime(previous.retrieved_at)}.</span>
        </div>}
        {expired ? <p className="notice live-geoip-expired" role="status">
          Hồ sơ GeoIP đã hết hạn. Hãy tra cứu lại để tiếp tục đánh giá.
        </p> : selected && <p className="live-geoip-selected" role="status">
          <CheckCircle2 aria-hidden="true" />Đang dùng GeoIP thực tế để đánh giá.
        </p>}
        <button type="button" className="button primary live-geoip-action"
          disabled={pending || expired || selected || !lookup.profile.coordinates} onClick={onUse}>
          Dùng GeoIP thực tế để đánh giá
        </button>
      </div>}
    </section>
  )
}