import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip } from 'react-leaflet'
import type { Coordinates } from '../types'

type MapViewProps = { device: Coordinates; target: Coordinates }

export function MapView({ device, target }: MapViewProps) {
  return (
    <MapContainer center={[target.latitude, target.longitude]} zoom={14} scrollWheelZoom={false}>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <Circle center={[target.latitude, target.longitude]} radius={100}>
        <Tooltip>Vùng điểm danh · 100 m</Tooltip>
      </Circle>
      <CircleMarker center={[device.latitude, device.longitude]} pathOptions={{ color: '#a14417' }}>
        <Tooltip>Thiết bị</Tooltip>
      </CircleMarker>
    </MapContainer>
  )
}