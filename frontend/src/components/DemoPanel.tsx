import { useEffect, useRef, useState } from 'react'
import { ChevronRight, Play, Square, Timer } from 'lucide-react'
import { demoScenarios } from '../demoCases'
import type { DemoScenario } from '../demoCases'
import type { EvaluationResult } from '../types'
import './demo.css'

export type DemoProgress = {
  caseId: string
  sessionId: string | null
  result: EvaluationResult | null
  stopped?: boolean
}

export function DemoPanel({ ready, busy, sessionId, startedAt, hasReal, hasProfile, progress, onRun, onContinue, onOrigin }: {
  ready: boolean
  busy: boolean
  sessionId: string | null
  startedAt: string | null
  hasReal: boolean
  hasProfile: (id: string) => boolean
  progress: DemoProgress | null
  onRun: (scenario: DemoScenario) => void
  onContinue: (scenario: DemoScenario) => void
  onOrigin: () => void
}) {
  const [selected, setSelected] = useState(demoScenarios[0])
  const [now, setNow] = useState(() => Date.now())
  const stageRef = useRef<HTMLDivElement>(null)
  const outcomeRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(timer)
  }, [])

  const current = progress?.caseId === selected.id ? progress : null
  const sameSession = Boolean(current?.sessionId && current.sessionId === sessionId)
  const remaining = sameSession && startedAt ? Math.max(0, Math.ceil((Date.parse(startedAt) + 60001 - now) / 1000)) : null
  const result = current?.result
  const stopped = current?.stopped && !sessionId
  const passed = result
    ? result.status === selected.expected && Boolean(result.geoip_warning) === selected.warning
    : stopped
  const finished = Boolean(result || stopped)

  useEffect(() => {
    if (finished) outcomeRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    else if (sameSession) stageRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [finished, sameSession, result])

  return <>
    <section className="panel-card demo-intro" aria-labelledby="demo-title">
      <h2 id="demo-title">Kịch bản bảo vệ đồ án</h2>
      <p>Chọn một ca. GeoGuard tự thiết lập tâm mẫu TP.HCM, tọa độ mô phỏng, sai số và GeoIP tương ứng.</p>
      <div className="demo-case-list" aria-label="Chọn kịch bản">
        {demoScenarios.map((scenario) => (
          <button key={scenario.id} type="button" aria-pressed={scenario.id === selected.id}
            onClick={() => setSelected(scenario)}>
            <span>{scenario.id}</span><strong>{scenario.title}</strong>
          </button>
        ))}
      </div>
    </section>
    <section className="panel-card demo-detail" aria-labelledby="demo-detail-title">
      <div className="demo-case-heading"><span>{selected.id}</span><h2 id="demo-detail-title">{selected.title}</h2></div>
      <p>{selected.explanation}</p>
      <div className="demo-expected"><span>Mong đợi</span><strong>{selected.expected}{selected.warning ? ' · Cảnh báo GeoIP' : ''}</strong></div>
      <button className="button primary demo-main-action" type="button"
        disabled={!ready || busy || !hasProfile(selected.configuration.profile)} onClick={() => onRun(selected)}>
        <Play aria-hidden="true" />{busy ? 'Đang xử lý…' : selected.kind === 'run' ? 'Chạy kịch bản' : 'Bắt đầu kịch bản'}
      </button>
      {selected.kind === 'ttl' && sameSession && !result && remaining !== null && <>
        <div ref={stageRef} className="demo-timer"><Timer aria-hidden="true" /><strong>{remaining > 0 ? `Chờ ${remaining} giây` : 'Dữ liệu đã hết hạn'}</strong></div>
        <progress max={61} value={61 - remaining} aria-label="Tiến độ chờ TTL" />
        <button type="button" className="button secondary demo-main-action" disabled={remaining > 0 || busy || !ready}
          onClick={() => onContinue(selected)}>Đánh giá dữ liệu hết hạn</button>
      </>}
      {selected.kind === 'stop' && sameSession && !stopped && (
        <div ref={stageRef}><button className="button secondary stop-button demo-main-action" disabled={busy || !ready}
          type="button" onClick={() => onContinue(selected)}><Square aria-hidden="true" />Dừng và kiểm tra</button></div>
      )}
      {current && !sameSession && !finished && <p className="notice">Phiên kịch bản đã thay đổi. Hãy bắt đầu lại.</p>}
      {finished && <div ref={outcomeRef} className="demo-outcome" data-pass={Boolean(passed)} role="status">
        <strong>{passed ? 'Đạt mong đợi' : 'Chưa đạt mong đợi'}</strong>
        {result ? <><p>{result.status} · {result.distance_m.toFixed(1)} m</p><p>{result.reason}</p>
          {result.geoip_warning && <p className="geoip-warning">{result.geoip_warning}</p>}
          <small>Đã lưu ca #{result.id} vào lịch sử.</small></> : <p>
          Phiên mô phỏng đã dừng. Nguồn hiện tại: {hasReal ? 'Thiết bị thật (trình duyệt)' : 'Đang chờ vị trí mới'}.
        </p>}
      </div>}
      <button type="button" className="button secondary demo-next" disabled={busy}
        onClick={() => setSelected(demoScenarios[(demoScenarios.indexOf(selected) + 1) % demoScenarios.length])}>
        Ca tiếp theo <ChevronRight aria-hidden="true" />
      </button>
    </section>
    <section className="panel-card demo-manual">
      <h2>Ca nghiệm thu tương tác thủ công</h2>
      <p><strong>TC05 · Quyền vị trí:</strong> Từ chối quyền GPS của trình duyệt và chọn một vị trí mẫu trong tab Vị trí gốc.</p>
      <button className="button secondary" type="button" onClick={onOrigin}>Mở Vị trí gốc</button>
      <p><strong>TC08 · Mất mạng:</strong> Tắt kết nối mạng trong công cụ phát triển của trình duyệt, thử đánh giá rồi bật lại. Lịch sử đã lưu vẫn còn.</p>
    </section>
  </>
}
