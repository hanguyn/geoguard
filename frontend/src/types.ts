export type Coordinates = { latitude: number; longitude: number }

export type CoordinateInput = Record<keyof Coordinates, string>

export type BrowserPosition = { coordinates: Coordinates; observedAt: number }

export type GeoIPProfile = { id: string; label: string; coordinates: Coordinates | null }

export type LiveGeoIPLookup = {
  profile: GeoIPProfile
  public_ip: string
  city: string | null
  region: string | null
  country: string | null
  isp: string | null
  asn: number | null
  retrieved_at: string
  expires_at: string
}

export type EvaluationResult = {
  id: number
  created_at: string
  source_label: string
  distance_m: number
  radius_m: number
  accuracy_m: number | null
  status: 'Trong vùng' | 'Ngoài vùng' | 'Cần xác minh'
  reason: string
  geoip_warning: string | null
}

export type SimulationStatus = {
  active: boolean
  session_id: string | null
  started_at: string | null
  coordinates: Coordinates | null
  source: 'simulation' | 'waiting'
}
