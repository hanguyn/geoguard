import { useEffect } from 'react'
import { icon } from 'leaflet'
import markerUrl from 'leaflet/dist/images/marker-icon.png'
import markerRetinaUrl from 'leaflet/dist/images/marker-icon-2x.png'
import shadowUrl from 'leaflet/dist/images/marker-shadow.png'
import { Circle, MapContainer, Marker, Popup, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import type { Coordinates } from '../types'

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

function position(point: Coordinates): [number, number] {
  return [point.latitude, point.longitude]
}

type MapViewProps = {
  device: Coordinates
  deviceLabel: string
  target: Coordinates
  draft: Coordinates
  focus: Coordinates
  onPick: (point: Coordinates) => void
}

function MapInteraction({ focus, onPick }: Pick<MapViewProps, 'focus' | 'onPick'>) {
  const map = useMap()
  useMapEvents({
    click: ({ latlng }) => onPick({ latitude: latlng.lat, longitude: latlng.wrap().lng }),
  })

  useEffect(() => {
    map.flyTo(position(focus), Math.max(map.getZoom(), 16))
  }, [focus, map])

  return null
}

export function MapView({ device, deviceLabel, target, draft, focus, onPick }: MapViewProps) {
  return (
    <MapContainer center={position(target)} zoom={16} scrollWheelZoom={false}>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <MapInteraction focus={focus} onPick={onPick} />
      <Circle center={position(target)} radius={100} interactive={false} />
      <Marker position={position(device)} icon={deviceIcon} title="Điểm thiết bị / Gốc">
        <Popup><strong>Điểm thiết bị / Gốc</strong><br />{deviceLabel}</Popup>
      </Marker>
      <Marker
        position={position(draft)}
        draggable
        icon={targetIcon}
        title="Điểm mô phỏng / Tâm vùng kiểm thử"
        eventHandlers={{
          dragend: ({ target: marker }) => {
            const point = marker.getLatLng().wrap()
            onPick({ latitude: point.lat, longitude: point.lng })
          },
        }}
      >
        <Popup><strong>Điểm mô phỏng / Tâm vùng kiểm thử</strong><br />Kéo ghim để chỉnh tọa độ.</Popup>
      </Marker>
    </MapContainer>
  )
}