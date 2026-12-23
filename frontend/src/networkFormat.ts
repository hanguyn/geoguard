import type { FailoverOutcome, Gateway, Metrics } from './networkTypes'

const numberFormat = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })

export function fmt(value?: number | null, unit = '') {
  return value == null || !Number.isFinite(value) ? '—' : `${numberFormat.format(value)}${unit}`
}

export function dateTime(value?: string | null) {
  return value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString('vi-VN') : '—'
}

export function formatProfile(metrics?: Metrics | null) {
  if (metrics?.configured_delay_ms == null && metrics?.configured_loss_pct == null) return '—'
  return `${fmt(metrics.configured_delay_ms, ' ms')} / ${fmt(metrics.configured_loss_pct, '%')}`
}

export const gatewayHealthLabels: Record<Gateway['status'], string> = {
  healthy: 'Khả dụng', unhealthy: 'Gặp sự cố', unavailable: 'Không khả dụng', planned: 'Chưa triển khai', stale: 'Số liệu cũ',
}

export const failoverOutcomeLabels: Record<FailoverOutcome, string> = {
  pending: 'Đang chuyển', success: 'Thành công', failure: 'Thất bại', no_candidate: 'Chưa có Gateway', interrupted: 'Gián đoạn',
}

export const sessionStateLabels: Record<string, string> = {
  connected: 'Đã kết nối', disconnected: 'Đã ngắt', error: 'Lỗi kết nối', connecting: 'Đang kết nối', unavailable: 'Không khả dụng',
}
