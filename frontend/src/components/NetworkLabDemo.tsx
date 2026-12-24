import { useEffect, useState } from 'react'
import { RotateCcw, Unplug } from 'lucide-react'
import { dateTime, failoverOutcomeLabels, fmt, sessionStateLabels } from '../networkFormat'
import type { FailoverEvent, Gateway, LabOutage, NetworkState, RecoveryStatus } from '../networkTypes'

function Countdown({ expiresAt }: { expiresAt: string }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const seconds = Math.ceil((Date.parse(expiresAt) - now) / 1000)
  return <span className="net-lab-countdown" title={dateTime(expiresAt)}>
    {seconds > 0 ? `Còn ${seconds} giây` : 'Chờ agent xác nhận khôi phục'}
  </span>
}

export function NetworkLabDemo({ outage, status, gateways, recovery, events, isAdmin, busy, stale, onChange }: {
  outage: LabOutage | null
  status: NetworkState | null
  gateways: Gateway[]
  recovery: RecoveryStatus | null
  events: FailoverEvent[]
  isAdmin: boolean
  busy: string
  stale: boolean
  onChange: (gatewayId: string | null) => void
}) {
  const connected = status?.state === 'connected' && status.available && status.handshake_at
  const source = connected ? gateways.find((item) => item.id === status.gateway_id && item.kind === 'lab') : undefined
  const standby = gateways.some((item) => item.kind === 'lab' && item.id !== source?.id && item.region === source?.region
    && item.available && item.status === 'healthy' && status?.configured_gateway_ids.includes(item.id))
  const armed = recovery?.enabled && recovery.armed && recovery.region === source?.region
  const active = outage?.active === true
  const ready = isAdmin && !stale && !!outage && !!source && !!armed && standby && !busy
  const event = active && outage.started_at ? events.find((item) =>
    item.source_gateway_id === outage.gateway_id && Date.parse(item.started_at) >= Date.parse(outage.started_at!)
  ) : undefined
  const confirmed = !stale && event?.outcome === 'success' && source?.id === event.target_gateway_id

  let hint = ''
  if (!isAdmin) hint = 'Chỉ quản trị viên có thể tạo sự cố hoặc khôi phục Gateway.'
  else if (!outage || stale) hint = 'Đang chờ đồng bộ trạng thái lab.'
  else if (!active && !source) hint = 'Kết nối một Gateway lab trong tab VPN để bắt đầu.'
  else if (!active && !armed) hint = 'Bật Tự động khôi phục kết nối trong tab VPN.'
  else if (!active && !standby) hint = 'Cần ít nhất một Gateway dự phòng khả dụng trong cùng vùng.'

  return <section className="net-card net-full net-lab-demo">
    <div className="net-section-head">
      <h3><Unplug aria-hidden="true" />Thử chuyển Gateway khi mất kết nối</h3>
      <span className={`net-chip ${active ? 'pending' : 'lab'}`}>
        {active ? `Đang chặn ${outage.gateway_id}` : outage ? 'Docker Lab' : 'Chờ trạng thái'}
      </span>
    </div>
    <p className="net-hint">Agent chặn Gateway đang dùng trong 60 giây ở Docker Lab. Routing Engine chọn Gateway dự phòng
      và giữ kill switch trong khi chuyển. Máy Windows vẫn dùng mạng hiện tại.</p>
    {active && <div className="net-lab-result" role="status">
      <div>Gateway bị chặn <strong>{outage.gateway_id}</strong>
        {outage.expires_at && <Countdown key={outage.expires_at} expiresAt={outage.expires_at} />}
      </div>
      <p>{confirmed ? `Đã chuyển sang ${source?.id} · ${fmt(event.duration_ms, ' ms')} cho lần kết nối lại.`
        : event ? `Sự kiện chuyển tuyến gần nhất — ${failoverOutcomeLabels[event.outcome]}.`
          : 'Đang chờ Routing Engine ghi nhận sự cố.'}</p>
      <small>{stale || !status ? 'Chờ đồng bộ kết nối' : `${sessionStateLabels[status.state]} · ${status.gateway_id ?? '—'}`}</small>
    </div>}
    {hint && <p className="net-hint">{hint}</p>}
    <div className="net-actions">
      {active ? <button type="button" className="net-button secondary" disabled={!isAdmin || !!busy}
        onClick={() => onChange(null)}><RotateCcw aria-hidden="true" />Khôi phục Gateway</button>
        : <button type="button" className="net-button danger" disabled={!ready}
          onClick={() => source && onChange(source.id)}><Unplug aria-hidden="true" />Mô phỏng sự cố 60 giây</button>}
    </div>
  </section>
}
