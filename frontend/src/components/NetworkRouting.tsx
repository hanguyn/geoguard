import { Router, Zap } from 'lucide-react'
import type { Candidate, Gateway, NetworkState, Recommendation, Weights } from '../networkTypes'
import { fmt, gatewayHealthLabels } from '../networkFormat'

const weightFields: Array<{ key: keyof Weights; label: string; short: string }> = [
  { key: 'latency', label: 'Độ trễ', short: 'Độ trễ' },
  { key: 'packet_loss', label: 'Mất gói', short: 'Mất gói' },
  { key: 'load', label: 'Tải Gateway', short: 'Tải' },
  { key: 'bandwidth', label: 'Băng thông', short: 'Băng thông' },
]

function RankedGateway({ candidate, gateway, best, selected, active, busy, onSelect }: {
  candidate: Candidate
  gateway?: Gateway
  best: boolean
  selected: boolean
  active: boolean
  busy: boolean
  onSelect: () => void
}) {
  const eligible = candidate.eligible && gateway?.available !== false
  return <article className={`net-ranked-gateway${selected ? ' selected' : ''}`}>
    <div className="net-ranked-heading">
      <div><strong>{candidate.gateway_id}</strong><span>{candidate.label}</span></div>
      <div className="net-ranked-badges">
        {active && <span className="net-chip connected">Đang dùng</span>}
        {best && <span className="net-chip lab">Đề xuất</span>}
        {gateway && <span className={`net-chip ${gateway.status}`}>{gatewayHealthLabels[gateway.status]}</span>}
      </div>
      <div className="net-rank-score"><b>{fmt(candidate.score)}</b><small>Điểm / 1000</small></div>
    </div>
    <dl className="net-score-components" aria-label={`Chi phí thành phần ${candidate.gateway_id}`}>
      {weightFields.map(({ key, short }) => <div key={key}><dt>{short}</dt><dd>{fmt(candidate.components[key])}</dd></div>)}
    </dl>
    <div className="net-ranked-footer">
      <small>{candidate.reason}</small>
      <button className={`net-button ${selected ? 'primary' : 'secondary'}`} type="button" aria-label={`Chọn ${candidate.gateway_id}`}
        aria-pressed={selected} disabled={busy || !eligible} onClick={onSelect}>{selected ? 'Đã chọn' : 'Chọn'}</button>
    </div>
  </article>
}

export function NetworkRouting({ gateways, region, regionOptions, weights, weightsValid, recommendation, selectedGatewayId,
  activeGatewayId, state, busy, canOperate, onRegion, onWeights, onRecommend, onSelect, onConnect, onConnectBest }: {
  gateways: Gateway[]
  region: string
  regionOptions: Array<{ id: string; name: string }>
  weights: Weights
  weightsValid: boolean
  recommendation: Recommendation | null
  selectedGatewayId: string | null
  activeGatewayId: string | null
  state: NetworkState['state']
  busy: boolean
  canOperate: boolean
  onRegion: (id: string) => void
  onWeights: (weights: Weights) => void
  onRecommend: () => void
  onSelect: (id: string) => void
  onConnect: (operation: 'connect' | 'reconnect') => void
  onConnectBest: () => void
}) {
  const sum = Object.values(weights).reduce((total, value) => total + value, 0)
  const eligibleSelection = recommendation?.candidates.some((item) =>
    item.gateway_id === selectedGatewayId && item.eligible && gateways.find((gateway) => gateway.id === item.gateway_id)?.available !== false,
  ) ?? false
  const canStart = canOperate && !busy && weightsValid && state !== 'connected' && state !== 'connecting' && state !== 'unavailable'
  const canReconnect = canOperate && !busy && weightsValid && state !== 'disconnected' && state !== 'connecting' && state !== 'unavailable'
  return <section className="net-card net-routing">
    <div className="net-section-head"><h3>Chọn Gateway phù hợp</h3><Router /></div>
    <label>Khu vực muốn truy cập<select value={region} disabled={busy} onChange={(event) => onRegion(event.target.value)}>
      {regionOptions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    <details className="net-weights"><summary>Trọng số Routing Engine</summary>
      <div className="net-inline net-weights-grid">{weightFields.map(({ key, label }) =>
        <label key={key}>{label} {sum > 0 && <span className="net-weight-percent">{fmt(weights[key] / sum * 100, '%')}</span>}
          <input type="number" min="0" max="1" step=".05" value={weights[key]} disabled={busy} aria-label={label}
            onChange={(event) => onWeights({ ...weights, [key]: Number(event.target.value) })} />
        </label>)}</div>
      <p className="net-hint">Điểm 0–1000; điểm nhỏ hơn được ưu tiên. Tổng trọng số được chuẩn hóa về 100%. Chỉ số chưa đo được chịu chi phí tối đa. Trọng số được lưu cho failover khi kết nối phiên.</p>
      {!weightsValid && <p className="net-error">Mỗi trọng số phải nằm trong khoảng 0–1 và tổng phải lớn hơn 0.</p>}
    </details>
    <div className="net-actions">
      <button className="net-button secondary" disabled={busy || !weightsValid} onClick={onRecommend}>Tìm Gateway</button>
      <button className="net-button primary" disabled={!canStart || !eligibleSelection} onClick={() => onConnect('connect')}>Kết nối</button>
      <button className="net-button secondary" disabled={!canReconnect || !eligibleSelection} onClick={() => onConnect('reconnect')}>Kết nối lại</button>
      <button className="net-button secondary net-best-connect" disabled={!canStart} onClick={onConnectBest}><Zap />Tự động chọn &amp; kết nối</button>
    </div>
    {recommendation && <div className="net-recommendation">
      <div className="net-section-head">
        <strong>{recommendation.selected_gateway_id ? `Đề xuất: ${recommendation.selected_gateway_id}` : 'Chưa có Gateway đủ điều kiện tại vùng này'}</strong>
        {recommendation.selected_gateway_id && selectedGatewayId !== recommendation.selected_gateway_id &&
          <button type="button" className="net-button secondary" disabled={busy} onClick={() => onSelect(recommendation.selected_gateway_id!)}>Dùng đề xuất</button>}
      </div>
      {selectedGatewayId && <p className="net-hint">Gateway đã chọn: <strong>{selectedGatewayId}</strong>{state === 'connected' && selectedGatewayId !== activeGatewayId ? ' · Bấm Kết nối lại để chuyển Gateway.' : ''}</p>}
      <div className="net-rank-list">
        {recommendation.candidates.map((candidate) => <RankedGateway key={candidate.gateway_id} candidate={candidate}
          gateway={gateways.find((gateway) => gateway.id === candidate.gateway_id)}
          best={candidate.gateway_id === recommendation.selected_gateway_id} selected={candidate.gateway_id === selectedGatewayId}
          active={state === 'connected' && candidate.gateway_id === activeGatewayId} busy={busy}
          onSelect={() => onSelect(candidate.gateway_id)} />)}
      </div>
      {recommendation.candidates.length > 0 && <p className="net-hint">Chi phí từng tiêu chí được chuẩn hóa về thang 0–1000. Dấu — biểu thị chưa có phép đo.</p>}
    </div>}
  </section>
}
