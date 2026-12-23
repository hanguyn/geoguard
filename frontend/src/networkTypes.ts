import type { Coordinates } from './types'
export type Role = 'admin' | 'operator' | 'viewer'
export type User = { id: number; username: string; role: Role; active?: boolean; created_at?: string }
export type AuthStatus = { configured: boolean; user: User | null }
export type AuthResponse = { token: string; user: User }

export type Metrics = {
  latency_ms: number | null
  packet_loss_pct: number | null
  load_pct: number | null
  bandwidth_mbps: number | null
  cpu_percent?: number | null
  memory_percent?: number | null
  throughput_mbps?: number | null
  active_connections?: number | null
  monitored_at?: string | null
  cpu_scope?: string | null
  memory_scope?: string | null
  measurement_scope?: string | null
  probe_kind?: string | null
}

export type Gateway = {
  id: string
  label: string
  region: string
  country_code: string | null
  city: string | null
  latitude: number | null
  longitude: number | null
  endpoint: string | null
  public_key: string | null
  kind: 'lab' | 'remote'
  available: boolean
  status: 'healthy' | 'unhealthy' | 'unavailable' | 'planned' | 'stale'
  metrics: Metrics
  reason: string | null
}
export type NetworkState = {
  available: boolean
  state: 'disconnected' | 'connecting' | 'connected' | 'error' | 'unavailable'
  gateway_id: string | null
  configured_gateway_ids: string[]
  handshake_at: string | null
  rx_bytes: number | null
  tx_bytes: number | null
  metrics: Metrics | null
  reason: string | null
}
export type Candidate = {
  gateway_id: string
  label: string
  eligible: boolean
  score: number | null
  reason: string
  components: Record<string, number | null>
}
export type Recommendation = { selected_gateway_id: string | null; candidates: Candidate[] }
export type Weights = { latency: number; packet_loss: number; load: number; bandwidth: number }
export type Evidence = { status: string; detail?: string; [key: string]: unknown }
export type SecurityReport = { available: boolean; gateway_id: string | null; checked_at: string | null; checks: Record<string, Evidence>; reason: string | null }
export type SessionRecord = { id: number | string; gateway_id: string; started_at: string; ended_at: string | null; state: string }
export type AuditRecord = { id: number; created_at: string; actor_username: string | null; action: string; outcome: string; subject: string | null }
export type IPInspection = { public_ip: string; city: string | null; region: string | null; country: string | null; country_code: string | null; isp: string | null; organization: string | null; asn: number | null; coordinates: Coordinates; classification: string; classification_evidence: string; source: string; checked_at: string }
export type Place = { display_name: string; lat: number; lon: number; country_code: string | null }
export type RecoveryStatus = { available: boolean; enabled: boolean | null; attempts: number | null; last_attempt_at: string | null; armed: boolean | null; reason: string | null }
export type MonitoringSample = { state: string; gateway_id: string | null; observed_at: string; metrics: Metrics }
