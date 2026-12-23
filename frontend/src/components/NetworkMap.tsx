import { useEffect } from 'react'
import { CircleMarker, MapContainer, Polyline, TileLayer, Tooltip, useMap, useMapEvents } from 'react-leaflet'
import { latLng } from 'leaflet'
import type { Coordinates } from '../types'
import type { Gateway } from '../networkTypes'

import { REGIONS } from '../networkRegions'

function MapEvents({ focus, onPoint }: { focus: Coordinates | null; onPoint?: (point: Coordinates) => void }) {
  const map = useMap()
  useMapEvents({ click: ({ latlng }) => onPoint?.({ latitude: latlng.lat, longitude: latlng.wrap().lng }) })
  useEffect(() => {
    if (focus) map.flyTo([focus.latitude, focus.longitude], Math.max(map.getZoom(), 4), { duration: .35 })
  }, [focus, map])
  return null
}

export function NetworkMap({ gateways, region, onRegion, inspected, egress, focus, onPoint }: {
  gateways: Gateway[]
  region: string
  onRegion: (region: string) => void
  inspected: Coordinates | null
  egress: Coordinates | null
  focus: Coordinates | null
  onPoint?: (point: Coordinates) => void
}) {
  const target = REGIONS.find((item) => item.id === region)?.point
  const origin = inspected && latLng(inspected.latitude, inspected.longitude)
  const destination = target && latLng(target.latitude, target.longitude)
  return <div className="network-map-frame">
    <MapContainer center={[28, 107]} zoom={2} minZoom={1} worldCopyJump className="network-map">
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
        url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxNativeZoom={19} />
      <MapEvents focus={focus} onPoint={onPoint} />
      {origin && destination && <Polyline positions={[origin, destination]} pathOptions={{ color: '#d97706', dashArray: '7 7', weight: 3 }}>
        <Tooltip>{Math.round(origin.distanceTo(destination) / 1000).toLocaleString('vi-VN')} km tới vị trí mục tiêu (địa lý)</Tooltip>
      </Polyline>}
      {REGIONS.map((item) => item.point && <CircleMarker key={item.id} center={[item.point.latitude, item.point.longitude]}
        radius={region === item.id ? 12 : 8} pathOptions={{
          color: region === item.id ? '#d97706' : '#475569',
          fillColor: region === item.id ? '#f59e0b' : '#e2e8f0', fillOpacity: .9, weight: 2,
        }} eventHandlers={{ click: () => onRegion(item.id) }}>
        <Tooltip>{item.name} · khu vực mục tiêu</Tooltip>
      </CircleMarker>)}
      {gateways.filter((gateway) => gateway.latitude !== null && gateway.longitude !== null).map((gateway) =>
        <CircleMarker key={gateway.id} center={[gateway.latitude!, gateway.longitude!]} radius={10}
          pathOptions={{ color: gateway.available ? '#0f766e' : '#94a3b8', fillOpacity: .85 }}
          eventHandlers={{ click: () => onRegion(gateway.region) }}>
          <Tooltip>{gateway.label} · {gateway.status}</Tooltip>
        </CircleMarker>)}
      {egress && <CircleMarker center={[egress.latitude, egress.longitude]} radius={11}
        pathOptions={{ color: '#0f766e', fillColor: '#14b8a6', fillOpacity: .35, weight: 3 }}>
        <Tooltip permanent>IP đầu ra đã xác minh</Tooltip>
      </CircleMarker>}
      {inspected && <CircleMarker center={[inspected.latitude, inspected.longitude]} radius={8}
        pathOptions={{ color: '#2563eb', fillColor: '#3b82f6', fillOpacity: .9 }}>
        <Tooltip permanent>IP đã tra cứu</Tooltip>
      </CircleMarker>}
    </MapContainer>
    <div className="network-map-legend"><span><i className="dot target" />Khu vực mục tiêu</span>
      <span><i className="dot active" />Gateway khả dụng</span><span><i className="dot inactive" />Gateway chưa khả dụng</span>
      <span><i className="dot inspected" />IP tra cứu</span>
      {egress && <span><i className="dot egress" />IP đầu ra đo từ agent</span>}
      {origin && destination && <span><i className="dot target-line" />Khoảng cách địa lý đến mục tiêu</span>}</div>
  </div>
}
