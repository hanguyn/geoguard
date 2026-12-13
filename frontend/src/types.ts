export type Coordinates = { latitude: number; longitude: number }

export type CoordinateInput = Record<keyof Coordinates, string>

export type EvaluationResult = {
  distance_m: number
  radius_m: number
  status: 'Trong vùng' | 'Ngoài vùng' | 'Cần xác minh'
}

export type SimulationStatus = {
  active: boolean
  session_id: string | null
  started_at: string | null
  coordinates: Coordinates | null
  source: 'simulation' | 'waiting'
}
