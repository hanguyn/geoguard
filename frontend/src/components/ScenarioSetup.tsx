import { Crosshair, MapPin, MousePointer2 } from 'lucide-react'
import { latLng } from 'leaflet'
import { formatPoint } from '../location'
import type { Coordinates } from '../types'
import { PointEditor } from './PointEditor'
import type { MapMode } from './MapView'

const sample = { latitude: 10.7546, longitude: 106.683 }
const scenarios = [
  { label: 'Trong vùng', distance: 30 },
  { label: 'Sát biên', distance: 95 },
  { label: 'Ngoài vùng', distance: 180 },
]

function offsetNorth(point: Coordinates, meters: number): Coordinates {
  const delta = meters / 6371000 * 180 / Math.PI
  return { latitude: point.latitude + (point.latitude + delta > 90 ? -delta : delta), longitude: point.longitude }
}

export function ScenarioSetup({ target, simulation, origin, mode, onMode, onTarget, onSimulation, onPreset }: {
  target: Coordinates | null
  simulation: Coordinates | null
  origin: Coordinates | null
  mode: MapMode
  onMode: (mode: MapMode) => void
  onTarget: (point: Coordinates) => void
  onSimulation: (point: Coordinates) => void
  onPreset: (point: Coordinates) => void
}) {
  const distance = target && simulation ? latLng(target.latitude, target.longitude).distanceTo(
    latLng(simulation.latitude, simulation.longitude),
  ) : null

  return <>
    <section className="panel-card workflow-card">
      <div className="card-heading">
        <span className="feature-icon target"><Crosshair aria-hidden="true" /></span>
        <h2>1. Chọn vùng điểm danh</h2><span className="radius-tag">100 m</span>
      </div>
      <p className="point-summary">{target ? formatPoint(target) : 'Chưa đặt tâm vùng'}</p>
      <div className="workflow-actions">
        <button className="button secondary" type="button" aria-pressed={mode === 'target'}
          onClick={() => onMode(mode === 'target' ? 'browse' : 'target')}>
          <MousePointer2 aria-hidden="true" />{mode === 'target' ? 'Bấm lên bản đồ…' : 'Đặt trên bản đồ'}
        </button>
        <button className="button secondary" type="button" disabled={!origin} onClick={() => origin && onTarget(origin)}>
          Dùng vị trí gốc
        </button>
        <button className="button secondary" type="button" onClick={() => onTarget(sample)}>Tâm mẫu TP.HCM</button>
      </div>
      <details className="advanced-point"><summary>Tìm địa chỉ hoặc nhập tọa độ</summary>
        <PointEditor kind="target" point={target} onSelect={onTarget} />
      </details>
    </section>
    <section className="panel-card workflow-card">
      <div className="card-heading">
        <span className="feature-icon simulation"><MapPin aria-hidden="true" /></span>
        <h2>2. Chọn ca mô phỏng</h2>
      </div>
      <p className="point-summary">{distance === null ? 'Chưa đặt điểm mô phỏng'
        : `Điểm thử cách tâm ${distance.toFixed(1)} m`}</p>
      <div className="scenario-grid">
        {scenarios.map(({ label, distance: meters }) => (
          <button type="button" key={label} className="scenario-option" disabled={!target}
            aria-pressed={distance !== null && Math.abs(distance - meters) < 0.2}
            onClick={() => target && onPreset(offsetNorth(target, meters))}>
            <strong>{label}</strong><span>{meters} m</span>
          </button>
        ))}
      </div>
      <button className="button secondary workflow-map" type="button" aria-pressed={mode === 'simulation'}
        onClick={() => onMode(mode === 'simulation' ? 'browse' : 'simulation')}>
        <MousePointer2 aria-hidden="true" />{mode === 'simulation' ? 'Bấm lên bản đồ…' : 'Chọn điểm tùy ý trên bản đồ'}
      </button>
      <details className="advanced-point"><summary>Tìm địa chỉ hoặc nhập tọa độ</summary>
        <PointEditor kind="simulation" point={simulation} onSelect={onSimulation} />
      </details>
      <p className="hint">Ca mẫu dùng sai số 10 m. Chỉnh sai số hoặc GeoIP ở bước 3 nếu cần.</p>
    </section>
  </>
}
