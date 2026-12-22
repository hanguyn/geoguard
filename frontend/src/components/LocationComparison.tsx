import { latLng } from 'leaflet'
import { Crosshair, GitCompareArrows, Globe2, LocateFixed, MapPin } from 'lucide-react'
import { formatPoint } from '../location'
import type { Coordinates, GeoIPProfile } from '../types'
import './comparison.css'

export type ComparisonGeoIP = GeoIPProfile

const number = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 })
const kilometers = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })

function distance(from: Coordinates | null, to: Coordinates | null) {
  return from && to
    ? latLng(from.latitude, from.longitude).distanceTo(latLng(to.latitude, to.longitude))
    : null
}

function formatDistance(meters: number | null) {
  if (meters === null) return 'Chưa đủ dữ liệu'
  return meters >= 1000 ? `${kilometers.format(meters / 1000)} km` : `${number.format(meters)} m`
}

export function LocationComparison({ real, activePoint, simulation, geoip, target }: {
  real: Coordinates | null
  activePoint: Coordinates | null
  simulation: Coordinates | null
  geoip: ComparisonGeoIP | null
  target: Coordinates | null
}) {
  const sim = activePoint ?? simulation
  const geo = geoip?.coordinates ?? null
  const networkGeoIP = geoip?.id.startsWith('live:') === true
  const sources = [
    { key: 'real', title: 'GPS thật', Icon: LocateFixed, point: real,
      state: real ? 'Vị trí từ trình duyệt' : 'Chưa nhận được GPS trình duyệt' },
    { key: 'simulation', title: 'Mô phỏng', Icon: MapPin, point: sim,
      state: activePoint ? 'Đang có hiệu lực' : simulation ? 'Điểm nháp · chưa chạy phiên' : 'Chưa đặt điểm mô phỏng' },
    { key: 'geoip', title: networkGeoIP ? 'GeoIP thực' : 'GeoIP mẫu', Icon: Globe2, point: geo,
      state: geoip?.label ?? 'Chưa chọn hồ sơ GeoIP' },
  ]
  const pairs = [
    { label: 'GPS thật ↔ Mô phỏng', meters: distance(real, sim), variant: 'real-simulation' },
    { label: 'GPS thật ↔ GeoIP', meters: distance(real, geo), variant: 'real-geoip' },
    { label: 'Mô phỏng ↔ GeoIP', meters: distance(sim, geo), variant: 'simulation-geoip' },
  ]

  return (
    <section className="panel-card comparison-panel" aria-labelledby="comparison-title">
      <div className="card-heading">
        <span className="feature-icon comparison-icon"><GitCompareArrows aria-hidden="true" /></span>
        <h2 id="comparison-title">So sánh vị trí</h2>
      </div>
      <p className="comparison-intro">Đối chiếu ba nguồn vị trí và khoảng cách đến tâm vùng kiểm thử.</p>
      <div className="comparison-sources">
        {sources.map(({ key, title, Icon, point, state }) => (
          <div className={`comparison-source ${key}`} key={key}>
            <span className="comparison-source-icon"><Icon aria-hidden="true" /></span>
            <div className="comparison-source-description">
              <strong>{title}</strong>
              <span>{state}</span>
              {point && <span className="comparison-coordinate">{formatPoint(point)}</span>}
            </div>
            <div className="comparison-to-target">
              <span><Crosshair size={13} aria-hidden="true" /> Đến tâm</span>
              <strong>{formatDistance(distance(point, target))}</strong>
            </div>
          </div>
        ))}
      </div>
      <h3 id="comparison-distances-title">Khoảng cách giữa các nguồn</h3>
      <dl className="comparison-distances" aria-labelledby="comparison-distances-title">
        {pairs.map(({ label, meters, variant }) => (
          <div key={label}>
            <dt><span className={`comparison-line-key ${variant}`} aria-hidden="true" />{label}</dt>
            <dd>{formatDistance(meters)}</dd>
          </div>
        ))}
      </dl>
      {!activePoint && simulation && <p className="hint">Khoảng cách mô phỏng hiện dùng điểm nháp, hãy chạy một phiên để đánh giá.</p>}
      {!real && <p className="hint">Vị trí gốc do người dùng nhập hoặc chọn trên bản đồ là dữ liệu thiết lập. GPS thật chỉ xuất hiện khi trình duyệt cung cấp tọa độ.</p>}
      {geo && <p className="hint">{networkGeoIP ? 'GeoIP thực là vị trí ước tính của IP công cộng mà backend sử dụng.' : 'GeoIP là dữ liệu mẫu.'} Cảnh báo lệch trên 50 km dựa trên nguồn vị trí được gửi đánh giá.</p>}
    </section>
  )
}
