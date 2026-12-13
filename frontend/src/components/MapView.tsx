import { useEffect } from 'react'
import { icon } from 'leaflet'
import markerUrl from 'leaflet/dist/images/marker-icon.png'
import markerRetinaUrl from 'leaflet/dist/images/marker-icon-2x.png'
import shadowUrl from 'leaflet/dist/images/marker-shadow.png'
import { Circle, MapContainer, Marker, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { GEOFENCE_RADIUS } from '../location'
import type { Coordinates } from '../types'
import type { DevicePoint } from './DeviceLocation'

const markerOptions = {
  iconUrl: markerUrl,
  iconRetinaUrl: markerRetinaUrl,
  shadowUrl,
  iconSize: [25, 41] as [number, number],
  iconAnchor: [12, 41] as [number, number],
  popupAnchor: [1, -34] as [number, number],
  shadowSize: [41, 41] as [number, number],
}
const deviceIcon = icon({ ...markerOptions, className: 'device-pin' })
const targetIcon = icon(markerOptions)
const simulationIcon = icon({ ...markerOptions, className: 'simulation-pin' })

function position(point: Coordinates): [number, number] {
  return [point.latitude, point.longitude]
}

type MapViewProps = {
  device: DevicePoint | null
  target: Coordinates | null
  simulation: Coordinates | null
  focus: Coordinates | null
  onPick: (kind: 'target' | 'simulation' | null, point: Coordinates) => void
}

function MapInteraction({ focus, onPick }: Pick<MapViewProps, 'focus' | 'onPick'>) {
  const map = useMap()
  useMapEvents({
    click: ({ latlng }) => onPick(null, { latitude: latlng.lat, longitude: latlng.wrap().lng }),
  })

  useEffect(() => {
    if (focus) map.setView(position(focus), Math.max(map.getZoom(), 16))
  }, [focus, map])

  return null
}

export function MapView({ device, target, simulation, focus, onPick }: MapViewProps) {
  const initial = focus ?? target ?? simulation ?? device?.point
  return (
    <MapContainer center={initial ? position(initial) : [0, 0]} zoom={initial ? 16 : 2} scrollWheelZoom={false}>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <MapInteraction focus={focus} onPick={onPick} />
      {target && <Circle center={position(target)} radius={GEOFENCE_RADIUS} interactive={false} />}
      {device && <Marker position={position(device.point)} icon={deviceIcon} title="Điểm thiết bị (Điểm gốc)">
        <Popup>{device.label}</Popup>
      </Marker>}
      {([
        { kind: 'target', point: target, markerIcon: targetIcon, label: 'Tâm vùng kiểm thử' },
        { kind: 'simulation', point: simulation, markerIcon: simulationIcon, label: 'Điểm mô phỏng' },
      ] as const).map(({ kind, point, markerIcon, label }) => point && (
        <Marker key={kind} position={position(point)} draggable icon={markerIcon} title={label}
          eventHandlers={{
            dragend: ({ target: marker }) => {
              const coordinates = marker.getLatLng().wrap()
              onPick(kind, { latitude: coordinates.lat, longitude: coordinates.lng })
            },
          }}>
          <Popup>{label}</Popup>
        </Marker>
      ))}
    </MapContainer>
  )
}
