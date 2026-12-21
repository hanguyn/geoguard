import type { Coordinates, CoordinateInput } from './types'

export const API = import.meta.env.VITE_API_URL?.replace(/\/+$/, '') || ''
export const GEOFENCE_RADIUS = 100

export function coordinateInput(point?: Coordinates | null): CoordinateInput {
  return point ? { latitude: String(point.latitude), longitude: String(point.longitude) }
    : { latitude: '', longitude: '' }
}

export function readCoordinates(input: CoordinateInput): Coordinates | null {
  if (!input.latitude.trim() || !input.longitude.trim()) return null
  const latitude = Number(input.latitude)
  const longitude = Number(input.longitude)
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
      Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null
  return { latitude, longitude }
}

export function formatPoint(point: Coordinates) {
  return `(${point.latitude.toFixed(5)}, ${point.longitude.toFixed(5)})`
}

export function offsetNorth(point: Coordinates, meters: number): Coordinates {
  const delta = meters / 6371000 * 180 / Math.PI
  return { latitude: point.latitude + (point.latitude + delta > 90 ? -delta : delta), longitude: point.longitude }
}