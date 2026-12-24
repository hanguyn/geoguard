import type { ReactNode } from 'react'
import { Activity, ArrowRight, Clock3, Network, Router, ShieldCheck } from 'lucide-react'
import type { FailoverEvent, Gateway, GatewayMonitoringSample, Metrics, MonitoringSample, NetworkState, SessionRecord } from '../networkTypes'
import { dateTime, failoverOutcomeLabels, fmt, formatProfile, gatewayHealthLabels, sessionStateLabels } from '../networkFormat'

type MetricKey = 'latency_ms' | 'packet_loss_pct' | 'throughput_mbps' | 'cpu_percent' | 'memory_percent' | 'load_pct'
type ChartPoint = { time: number; value: number | null }
type ChartSeries = { id: string; label: string; color: string; points: ChartPoint[] }

const colors = ['#2563eb', '#0f766e', '#c2410c', '#9333ea', '#475569']
const CHART_GAP_MS = 45000
const shortTime = new Intl.DateTimeFormat('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })

function metricValue(metrics: Metrics, key: MetricKey): number | null {
  const value = metrics[key]
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function chartPoints<T extends { observed_at: string; metrics: Metrics }>(samples: T[], key: MetricKey,
  include: (sample: T) => boolean = () => true): ChartPoint[] {
  return samples.map((sample) => ({ time: Date.parse(sample.observed_at), value: include(sample) ? metricValue(sample.metrics, key) : null }))
    .filter((point) => Number.isFinite(point.time)).sort((a, b) => a.time - b.time)
}

function MetricChart({ title, unit, series, minScale = 1 }: { title: string; unit: string; series: ChartSeries[]; minScale?: number }) {
  const all = series.flatMap((item) => item.points)
  const measured = all.filter((point) => point.value !== null)
  if (measured.length === 0) return <section className="net-card net-chart-card"><h3>{title}</h3>
    <div className="net-chart-empty"><Activity size={26} aria-hidden="true"/><p>Đang chờ số liệu đo.</p></div>
  </section>

  const latest = Math.max(...all.map((point) => point.time))
  const earliest = Math.min(...all.map((point) => point.time))
  const peak = Math.max(minScale, ...measured.map((point) => point.value!))
  const magnitude = 10 ** Math.floor(Math.log10(peak))
  const ceiling = Math.ceil(peak / magnitude) * magnitude
  const left = 43, right = 466, top = 14, bottom = 134
  const xOf = (time: number) => latest === earliest ? (left + right) / 2 : left + (time - earliest) / (latest - earliest) * (right - left)
  const yOf = (value: number) => bottom - value / ceiling * (bottom - top)
  const pathOf = (points: ChartPoint[]) => {
    let last: ChartPoint | null = null
    let path = ''
    for (const point of points) {
      if (point.value === null) { last = null; continue }
      path += `${last === null || point.time - last.time > CHART_GAP_MS ? 'M' : 'L'}${xOf(point.time).toFixed(1)},${yOf(point.value).toFixed(1)} `
      last = point
    }
    return path
  }

  return <section className="net-card net-chart-card"><h3>{title}</h3>
    <svg viewBox="0 0 480 162" className="net-chart" role="img" aria-label={`Biểu đồ ${title} theo thời gian`}>
      {[0, ceiling / 2, ceiling].map((value) => <g key={value}>
        <line x1={left} y1={yOf(value)} x2={right} y2={yOf(value)} className="net-chart-gridline" />
        <text x={left - 8} y={yOf(value)} dominantBaseline="middle" textAnchor="end">{fmt(value)}</text>
      </g>)}
      {series.map((item) => <g key={item.id}>
        <path d={pathOf(item.points)} fill="none" stroke={item.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        {item.points.map((point, index) => point.value !== null && <circle key={`${point.time}-${index}`} cx={xOf(point.time)} cy={yOf(point.value)} r="2.8" fill={item.color}>
          <title>{item.label} · {dateTime(new Date(point.time).toISOString())} · {fmt(point.value, unit)}</title>
        </circle>)}
      </g>)}
      <text x={left} y={152} textAnchor="start">{shortTime.format(earliest)}</text>
      {latest !== earliest && <text x={right} y={152} textAnchor="end">{shortTime.format(latest)}</text>}
    </svg>
    <ul className="net-chart-legend">{series.map((item) => <li key={item.id}>
      <span className="net-chart-dot" style={{ background: item.color }} />{item.label}<strong>{fmt(item.points.at(-1)?.value, unit)}</strong>
    </li>)}</ul>
  </section>
}

function GatewayComparison({ gateways, activeGatewayId }: { gateways: Gateway[]; activeGatewayId: string | null }) {
  return <section className="net-card net-full"><div className="net-section-head"><h3><Router />So sánh Gateway</h3><span className="net-hint">Underlay</span></div>
    <p className="net-hint">Netem là điều kiện được cấu hình cho lab. Các cột độ trễ, mất gói và tải bên phải lấy từ phép đo thực tế của agent.</p>
    <div className="net-table-wrap"><table className="net-table net-gateway-table"><thead><tr>
      <th>Gateway</th><th>Trạng thái</th><th>Netem cấu hình (delay / loss)</th><th>Độ trễ đo (ms)</th><th>Mất gói đo (%)</th><th>Tải (%)</th><th>Đo lúc</th>
    </tr></thead><tbody>
      {gateways.map((gateway) => <tr key={gateway.id} className={activeGatewayId === gateway.id ? 'net-active-row' : undefined}>
        <td><strong>{gateway.id}</strong><small>{gateway.label}</small></td>
        <td><div className="net-table-badges"><span className={`net-chip ${gateway.status}`}>{gatewayHealthLabels[gateway.status]}</span>
          {activeGatewayId === gateway.id ? <span className="net-chip connected">Đang dùng</span> : gateway.available && <span className="net-chip lab">Dự phòng</span>}</div></td>
        <td>{gateway.kind === 'lab' ? formatProfile(gateway.metrics) : '—'}</td>
        <td>{fmt(gateway.metrics.latency_ms)}</td><td>{fmt(gateway.metrics.packet_loss_pct)}</td><td>{fmt(gateway.metrics.load_pct)}</td>
        <td>{dateTime(gateway.metrics.monitored_at)}</td>
      </tr>)}
      {!gateways.length && <tr><td colSpan={7}>Đang chờ danh sách Gateway.</td></tr>}
    </tbody></table></div>
  </section>
}

export function FailoverTimeline({ events }: { events: FailoverEvent[] }) {
  return <section className="net-card net-full net-failover-history"><div className="net-section-head"><h3><Clock3 />Lịch sử chuyển Gateway</h3></div>
    {!events.length ? <p className="net-hint">Chưa ghi nhận lần khôi phục hoặc chuyển Gateway tự động.</p> : <div className="net-table-wrap">
      <table className="net-table"><thead><tr><th>Bắt đầu</th><th>Chuyển tuyến</th><th>Kết quả</th><th>Thời gian thử chuyển</th><th>Hoàn tất</th><th>Lý do</th></tr></thead>
        <tbody>{events.map((event) => <tr key={event.id}>
          <td>{dateTime(event.started_at)}</td>
          <td><span className="net-failover-route">{event.source_gateway_id}<ArrowRight size={14}/>{event.target_gateway_id ?? '—'}</span></td>
          <td><span className={`net-chip ${event.outcome}`}>{failoverOutcomeLabels[event.outcome] ?? event.outcome}</span></td>
          <td>{event.outcome === 'no_candidate' ? '—' : fmt(event.duration_ms, ' ms')}</td><td>{dateTime(event.finished_at)}</td><td className="net-reason-cell">{event.reason ?? '—'}</td>
        </tr>)}</tbody>
      </table></div>}
  </section>
}

export function NetworkMonitoring({ status, gateways, history, gatewayHistory, sessions, failoverEvents, syncedAt, children }: {
  status: NetworkState | null
  gateways: Gateway[]
  history: MonitoringSample[]
  gatewayHistory: GatewayMonitoringSample[]
  sessions: SessionRecord[]
  failoverEvents: FailoverEvent[]
  syncedAt: string | null
  children: ReactNode
}) {
  const metric = status?.metrics
  const configured = gateways.filter((gateway) => status?.configured_gateway_ids.includes(gateway.id))
  const activeGatewayId = status?.state === 'connected' ? status.gateway_id : null
  const peerIds = [...new Set([...configured.map((gateway) => gateway.id), ...gatewayHistory.map((sample) => sample.gateway_id)])].sort()
  const peerSeries = (key: MetricKey): ChartSeries[] => peerIds.map((id, index) => ({
    id, label: id, color: colors[index % colors.length],
    points: chartPoints(gatewayHistory.filter((sample) => sample.gateway_id === id), key,
      (sample) => sample.state !== 'unavailable' && sample.state !== 'stale' && sample.state !== 'planned'),
  }))
  const successEvents = failoverEvents.filter((event) => event.outcome === 'success')
  const lastSuccessful = successEvents[0]
  const sessionRows = [...history].sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at)).slice(0, 30)
  return <div className="network-grid net-monitoring">
    <section className="net-monitor-summary net-full" aria-label="Tổng quan giám sát">
      <div><span><Router />Gateway khả dụng</span><strong>{status?.available ? `${configured.filter((gateway) => gateway.available).length} / ${configured.length}` : '—'}</strong><small>Gateway được cấp cấu hình</small></div>
      <div><span><Network />Tunnel đang dùng</span><strong>{activeGatewayId ?? '—'}</strong><small>{status ? sessionStateLabels[status.state] : 'Chờ đồng bộ'}</small></div>
      <div><span><ShieldCheck />Lượt chuyển thành công</span><strong>{successEvents.length}</strong><small>{lastSuccessful ? `Gần nhất ${fmt(lastSuccessful.duration_ms, ' ms')}` : 'Trong lịch sử tải về'}</small></div>
      <div><span><Clock3 />Cập nhật</span><strong className="net-sync-time">{syncedAt ? shortTime.format(new Date(syncedAt)) : '—'}</strong><small>{syncedAt ? 'Đồng bộ gần nhất' : 'Đang chờ dữ liệu'}</small></div>
    </section>
    {children}
    <GatewayComparison gateways={gateways} activeGatewayId={activeGatewayId} />
    <section className="net-card net-full"><div className="net-section-head"><h3>Telemetry hiện tại</h3>
      <span className="net-chip lab">{metric?.probe_kind === 'tunnel' ? 'Tunnel' : metric?.probe_kind === 'underlay' ? 'Underlay' : 'Chưa đo'}</span></div>
      <dl className="net-metrics">
        <div><dt>Latency</dt><dd>{fmt(metric?.latency_ms, ' ms')}</dd></div>
        <div><dt>Packet loss</dt><dd>{fmt(metric?.packet_loss_pct, '%')}</dd></div>
        <div><dt>CPU {metric?.cpu_scope === 'gateway' ? 'gateway' : 'agent'}</dt><dd>{fmt(metric?.cpu_percent, '%')}</dd></div>
        <div><dt>RAM {metric?.memory_scope === 'gateway' ? 'gateway' : 'agent'}</dt><dd>{fmt(metric?.memory_percent, '%')}</dd></div>
        <div><dt>Throughput</dt><dd>{fmt(metric?.throughput_mbps, ' Mbps')}</dd></div>
        <div><dt>Kết nối</dt><dd>{fmt(metric?.active_connections)}</dd></div>
      </dl><p className="net-hint">Thời điểm đo: {dateTime(metric?.monitored_at)}. Dấu — biểu thị chỉ số chưa đo được. Băng thông khả dụng cần phép đo riêng.</p>
    </section>
    <MetricChart title="Độ trễ theo Gateway (ms)" unit=" ms" series={peerSeries('latency_ms')} minScale={10} />
    <MetricChart title="Mất gói theo Gateway (%)" unit="%" series={peerSeries('packet_loss_pct')} minScale={5} />
    <MetricChart title="Throughput tunnel (Mbps)" unit=" Mbps" minScale={1} series={[
      { id: 'throughput', label: 'Tunnel', color: colors[0], points: chartPoints(history, 'throughput_mbps', (sample) => sample.state === 'connected') },
    ]} />
    <MetricChart title="Tài nguyên CPU / RAM (%)" unit="%" minScale={10} series={[
      { id: 'cpu', label: 'CPU agent', color: colors[0], points: chartPoints(history, 'cpu_percent', (sample) => sample.metrics.cpu_scope === 'agent' || sample.metrics.cpu_scope == null) },
      { id: 'ram', label: 'RAM agent', color: colors[1], points: chartPoints(history, 'memory_percent', (sample) => sample.metrics.memory_scope === 'agent' || sample.metrics.memory_scope == null) },
    ]} />
    <FailoverTimeline events={failoverEvents} />
    <section className="net-card net-full"><h3>Lịch sử số đo gần nhất</h3>
      <div className="net-table-wrap"><table className="net-table"><thead><tr><th>Thời gian</th><th>Gateway</th><th>Trạng thái</th><th>Latency (ms)</th><th>Loss (%)</th><th>Mbps</th></tr></thead>
        <tbody>{sessionRows.map((item, index) => <tr key={`${item.observed_at}-${index}`}><td>{dateTime(item.observed_at)}</td><td>{item.gateway_id ?? '—'}</td><td>{sessionStateLabels[item.state] ?? item.state}</td><td>{fmt(item.metrics.latency_ms)}</td><td>{fmt(item.metrics.packet_loss_pct)}</td><td>{fmt(item.metrics.throughput_mbps)}</td></tr>)}</tbody></table>
        {!sessionRows.length && <p className="net-hint">Chưa có lịch sử số đo.</p>}</div>
    </section>
    <section className="net-card net-full"><h3>Lịch sử phiên kết nối</h3>
      <div className="net-table-wrap"><table className="net-table"><thead><tr><th>Gateway</th><th>Bắt đầu</th><th>Kết thúc</th><th>Trạng thái</th></tr></thead>
        <tbody>{sessions.map((session) => <tr key={session.id}><td>{session.gateway_id}</td><td>{dateTime(session.started_at)}</td><td>{dateTime(session.ended_at)}</td><td>{sessionStateLabels[session.state] ?? session.state}</td></tr>)}</tbody></table>
        {!sessions.length && <p className="net-hint">Chưa có phiên kết nối.</p>}</div>
    </section>
  </div>
}
