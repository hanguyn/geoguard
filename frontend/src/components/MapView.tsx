import { useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { divIcon } from 'leaflet'
import { Crosshair, Globe2, Hand, LocateFixed, MapPin, Maximize2 } from 'lucide-react'
import { Circle, CircleMarker, MapContainer, Marker, Polyline, Popup, TileLayer, Tooltip, ZoomControl, useMap, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { GEOFENCE_RADIUS } from '../location'
import type { Coordinates } from '../types'
import type { DevicePoint } from './DeviceLocation'
import type { ComparisonGeoIP } from './LocationComparison'
import './comparison.css'

export type PointMode = 'target' | 'simulation' | 'device'
export type MapMode = PointMode | 'browse'

type MarkerKind = PointMode | 'real' | 'active' | 'geoip'

const cartoKey = import.meta.env.VITE_CARTO_BASEMAP_KEY?.trim()
const osmAttribution = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
const tileUrl = cartoKey
  ? `https://basemaps.cartocdn.com/rastertiles/light_all/{z}/{x}/{y}{r}.png?key=${encodeURIComponent(cartoKey)}`
  : 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const tileAttribution = cartoKey
  ? `${osmAttribution} © <a href="https://carto.com/attributions">CARTO</a>`
  : osmAttribution

const mapTools = [
  { mode: 'browse', label: 'Di chuyển', Icon: Hand },
  { mode: 'target', label: 'Đặt Tâm vùng', Icon: Crosshair },
  { mode: 'simulation', label: 'Đặt Điểm mô phỏng', Icon: MapPin },
  { mode: 'device', label: 'Đặt Vị trí gốc', Icon: LocateFixed },
] as const

const markerIcons = {
  target: Crosshair, simulation: MapPin, device: LocateFixed,
  real: LocateFixed, active: MapPin, geoip: Globe2,
}

function position(point: Coordinates): [number, number] {
  return [point.latitude, point.longitude]
}

function samePoint(a: Coordinates | null, b: Coordinates | null) {
  return Boolean(a && b && a.latitude === b.latitude && a.longitude === b.longitude)
}

type MapViewProps = {
  device: DevicePoint | null
  target: Coordinates | null
  simulation: Coordinates | null
  activePoint: Coordinates | null
  real?: Coordinates | null
  geoip?: ComparisonGeoIP | null
  focus: Coordinates | null
  mode: MapMode
  onMode: (mode: MapMode) => void
  onPick: (kind: PointMode, point: Coordinates) => void
}

function MapInteraction({ focus, mode, onPick, overview }: Pick<MapViewProps, 'focus' | 'mode' | 'onPick'> & {
  overview: Coordinates[] | null
}) {
  const map = useMap()
  useMapEvents({
    click: ({ latlng }) => { if (mode !== 'browse') onPick(mode, { latitude: latlng.lat, longitude: latlng.wrap().lng }) },
  })

  useEffect(() => {
    if (!focus) return
    const zoom = Math.max(map.getZoom(), 16)
    const size = map.getSize()
    const offset = size.x <= 820 ? [0, size.y * 0.16] as const : [-198, 0] as const
    const center = map.project(position(focus), zoom).add([offset[0], offset[1]])
    map.setView(map.unproject(center, zoom), zoom)
  }, [focus, map])

  useEffect(() => {
    if (!overview?.length) return
    const size = map.getSize()
    const mapRect = map.getContainer().getBoundingClientRect()
    const sidebar = map.getContainer().closest('.workspace')?.querySelector('.simulator')?.getBoundingClientRect()
    const left = size.x > 820 && sidebar ? Math.min(sidebar.right - mapRect.left + 36, size.x - 104) : 32
    const bottom = size.x <= 820 && sidebar ? Math.min(mapRect.bottom - sidebar.top + 24, size.y * .75) : 48
    const top = Math.min(size.x <= 465 ? 145 : 80, Math.max(20, size.y - bottom - 76))
    map.fitBounds(overview.map(position), {
      paddingTopLeft: [left, top],
      paddingBottomRight: [40, bottom],
      maxZoom: 17,
    })
  }, [overview, map])

  return null
}

function PointMarker({ point, kind, label, children, onDrag, direction = 'top' }: {
  point: Coordinates
  kind: MarkerKind
  label: string
  children?: ReactNode
  onDrag?: (point: Coordinates) => void
  direction?: 'top' | 'bottom' | 'left' | 'right'
}) {
  const { element, icon } = useMemo(() => {
    const element = document.createElement('span')
    return {
      element,
      icon: divIcon({
        html: element, className: `map-marker ${kind}${kind === 'real' ? ' device' : ''}`, iconSize: [34, 34],
        iconAnchor: [17, 17], popupAnchor: [0, -17],
      }),
    }
  }, [kind])
  const Icon = markerIcons[kind]
  const offsets = { top: [0, -18], bottom: [0, 18], left: [-18, 0], right: [18, 0] } as const

  return (
    <Marker position={position(point)} icon={icon} title={label} alt={label} draggable={Boolean(onDrag)} zIndexOffset={onDrag ? 300 : kind === 'geoip' ? 0 : 100}
      eventHandlers={onDrag && {
        dragend: ({ target: marker }) => {
          const coordinates = marker.getLatLng().wrap()
          onDrag({ latitude: coordinates.lat, longitude: coordinates.lng })
        },
      }}>
      <Popup>{children ?? label}</Popup>
      <Tooltip permanent direction={direction} offset={[...offsets[direction]]}
        className="map-comparison-label">{label}</Tooltip>
      {createPortal(<Icon aria-hidden="true" />, element)}
    </Marker>
  )
}

export function MapView({ device, target, simulation, activePoint, real = null, geoip = null, focus, mode, onMode, onPick }: MapViewProps) {
  const [overview, setOverview] = useState<Coordinates[] | null>(null)
  const geoipPoint = geoip?.coordinates ?? null
  const geoipLabel = geoip?.id.startsWith('live:') ? 'GeoIP thực' : 'GeoIP mẫu'
  const simulationPoint = activePoint ?? simulation
  const draftIsActive = samePoint(simulation, activePoint)
  const geoipOverlaps = [target, real, device?.point ?? null, simulation, activePoint]
    .some((point) => samePoint(point, geoipPoint))
  const points = [target, real, device?.point, simulation, activePoint, geoipPoint]
    .filter((point): point is Coordinates => Boolean(point))
  const links = [
    { a: real, b: simulationPoint, color: '#7c3aed', dash: '7 5' },
    { a: real, b: geoipPoint, color: '#b45309', dash: '2 6' },
    { a: simulationPoint, b: geoipPoint, color: '#0f766e' },
  ]

  return (
    <>
      <MapContainer className={`workspace-map ${mode === 'browse' ? '' : 'picking'}`} center={[16, 107]} zoom={5} zoomControl={false}>
        <TileLayer
          attribution={tileAttribution}
          url={tileUrl}
          maxNativeZoom={19}
          maxZoom={20}
        />
        <ZoomControl position="bottomright" />
        <MapInteraction focus={focus} mode={mode} onPick={onPick} overview={overview} />
        {target && <Circle center={position(target)} radius={GEOFENCE_RADIUS} interactive={false}
          pathOptions={{ color: '#2563eb', weight: 2, fillColor: '#60a5fa', fillOpacity: 0.19 }} />}
        {links.map(({ a, b, color, dash }) => a && b && !samePoint(a, b)
          ? <Polyline key={color} positions={[position(a), position(b)]} interactive={false}
            pathOptions={{ color, dashArray: dash, weight: 3, opacity: .85 }} />
          : null)}
        {device && !samePoint(device.point, real) && <PointMarker point={device.point} kind="device"
          label="Vị trí gốc" direction="left">
          {device.label === 'Vị trí thực tế từ trình duyệt' && !real
            ? 'Vị trí gốc từ lần lấy GPS trước. GPS hiện chưa có dữ liệu.' : device.label}
        </PointMarker>}
        {real && <PointMarker point={real} kind="real" label="GPS thật" direction="left">
          Vị trí thực tế từ trình duyệt
        </PointMarker>}
        {target && <PointMarker point={target} kind="target" label="Tâm vùng kiểm thử" direction="bottom"
          onDrag={(point) => onPick('target', point)} />}
        {activePoint && <CircleMarker center={position(activePoint)} radius={23} interactive={false}
          pathOptions={{ color: '#7c3aed', weight: 3, fill: false, dashArray: '5 4' }} />}
        {activePoint && !draftIsActive && <PointMarker point={activePoint} kind="active"
          label="Mô phỏng đang có hiệu lực" direction="right" />}
        {simulation && <PointMarker point={simulation} kind="simulation"
          label={draftIsActive ? 'Mô phỏng đang có hiệu lực' : 'Điểm mô phỏng nháp'} direction="right"
          onDrag={(point) => onPick('simulation', point)} />}
        {geoipPoint && geoipOverlaps && <CircleMarker center={position(geoipPoint)} radius={28} interactive={false}
          pathOptions={{ color: '#b45309', weight: 3, fill: false, dashArray: '2 5' }} />}
        {geoipPoint && <PointMarker key={geoip?.id} point={geoipPoint} kind="geoip" label={geoipLabel}>
          {geoip?.label}
        </PointMarker>}
      </MapContainer>
      <div className="map-tools glass" role="group" aria-label="Chế độ đặt điểm trên bản đồ">
        {mapTools.map(({ mode: value, label, Icon }) => (
          <button key={value} type="button" aria-pressed={mode === value}
            onClick={() => onMode(value)}>
            <Icon aria-hidden="true" /><span>{label}</span>
          </button>
        ))}
      </div>
      <div className="comparison-map-controls glass">
        <button className="button secondary" type="button" disabled={!points.length} onClick={() => setOverview(points)}>
          <Maximize2 aria-hidden="true" />Xem tất cả vị trí
        </button>
        <details>
          <summary>Chú giải bản đồ</summary>
          <ul>
            <li><span className="map-key-dot target" />Tâm vùng</li>
            <li><span className="map-key-dot device" />Vị trí gốc thiết lập</li>
            <li><span className="map-key-dot real" />GPS thật</li>
            <li><span className="map-key-dot simulation" />Điểm mô phỏng nháp</li>
            <li><span className="map-key-dot active" />Mô phỏng đang có hiệu lực</li>
            <li><span className="map-key-dot geoip" />{geoipLabel}</li>
            <li><span className="comparison-line-key real-simulation" />GPS ↔ Mô phỏng</li>
            <li><span className="comparison-line-key real-geoip" />GPS ↔ GeoIP</li>
            <li><span className="comparison-line-key simulation-geoip" />Mô phỏng ↔ GeoIP</li>
          </ul>
        </details>
      </div>
    </>
  )
}
