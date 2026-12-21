import { useEffect, useMemo } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { divIcon } from 'leaflet'
import { Crosshair, Hand, LocateFixed, MapPin } from 'lucide-react'
import { Circle, CircleMarker, MapContainer, Marker, Popup, TileLayer, Tooltip, ZoomControl, useMap, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { GEOFENCE_RADIUS } from '../location'
import type { Coordinates } from '../types'
import type { DevicePoint } from './DeviceLocation'

export type PointMode = 'target' | 'simulation' | 'device'
export type MapMode = PointMode | 'browse'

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

function position(point: Coordinates): [number, number] {
  return [point.latitude, point.longitude]
}

type MapViewProps = {
  device: DevicePoint | null
  target: Coordinates | null
  simulation: Coordinates | null
  activePoint: Coordinates | null
  focus: Coordinates | null
  mode: MapMode
  onMode: (mode: MapMode) => void
  onPick: (kind: PointMode, point: Coordinates) => void
}

function MapInteraction({ focus, mode, onPick }: Pick<MapViewProps, 'focus' | 'mode' | 'onPick'>) {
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

  return null
}

function PointMarker({ point, kind, label, children, onPick }: {
  point: Coordinates
  kind: PointMode
  label: string
  children?: ReactNode
  onPick?: MapViewProps['onPick']
}) {
  const { element, icon } = useMemo(() => {
    const element = document.createElement('span')
    return {
      element,
      icon: divIcon({
        html: element, className: `map-marker ${kind}`, iconSize: [34, 34],
        iconAnchor: [17, 17], popupAnchor: [0, -17],
      }),
    }
  }, [kind])
  const Icon = mapTools.find((tool) => tool.mode === kind)?.Icon ?? MapPin

  return (
    <Marker position={position(point)} icon={icon} title={label} alt={label} draggable={Boolean(onPick)}
      eventHandlers={onPick && {
        dragend: ({ target: marker }) => {
          const coordinates = marker.getLatLng().wrap()
          onPick(kind, { latitude: coordinates.lat, longitude: coordinates.lng })
        },
      }}>
      <Popup>{children ?? label}</Popup>
      {createPortal(<Icon aria-hidden="true" />, element)}
    </Marker>
  )
}

export function MapView({ device, target, simulation, activePoint, focus, mode, onMode, onPick }: MapViewProps) {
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
        <MapInteraction focus={focus} mode={mode} onPick={onPick} />
        {target && <Circle center={position(target)} radius={GEOFENCE_RADIUS} interactive={false}
          pathOptions={{ color: '#2563eb', weight: 2, fillColor: '#60a5fa', fillOpacity: 0.19 }} />}
        {device && <PointMarker point={device.point} kind="device" label="Vị trí gốc">{device.label}</PointMarker>}
        {target && <PointMarker point={target} kind="target" label="Tâm vùng kiểm thử" onPick={onPick} />}
        {activePoint && <CircleMarker center={position(activePoint)} radius={23}
          pathOptions={{ color: '#16a34a', weight: 3, fill: false, dashArray: '5 4' }}>
          <Tooltip>Vị trí mô phỏng đang có hiệu lực</Tooltip>
        </CircleMarker>}
        {simulation && <PointMarker point={simulation} kind="simulation" label="Điểm mô phỏng" onPick={onPick} />}
      </MapContainer>
      <div className="map-tools glass" role="group" aria-label="Chế độ đặt điểm trên bản đồ">
        {mapTools.map(({ mode: value, label, Icon }) => (
          <button key={value} type="button" aria-pressed={mode === value}
            onClick={() => onMode(value)}>
            <Icon aria-hidden="true" /><span>{label}</span>
          </button>
        ))}
      </div>
    </>
  )
}
