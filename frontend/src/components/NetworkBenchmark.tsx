import { useEffect, useState } from 'react'
import type { AxiosInstance } from 'axios'
import { Download, Gauge, Play } from 'lucide-react'
import { dateTime, fmt } from '../networkFormat'
import type { BenchmarkRecord } from '../networkTypes'

const HISTORY_LIMIT = 20

function Rate({ value, peak, direction }: { value: number; peak: number; direction: 'upload' | 'download' }) {
  return <td className="net-rate">
    <strong>{fmt(value)}</strong>
    <div className="net-rate-track" aria-hidden="true">
      <div className={direction} style={{ width: `${value / peak * 100}%` }} />
    </div>
  </td>
}

export function NetworkBenchmark({ api, gatewayId, canOperate, busy, outageActive, perform }: {
  api: AxiosInstance
  gatewayId: string | null
  canOperate: boolean
  busy: string
  outageActive: boolean
  perform: (name: string, action: (isCurrent: () => boolean) => Promise<void>) => Promise<void>
}) {
  const [records, setRecords] = useState<BenchmarkRecord[] | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [reload, setReload] = useState(0)
  const measuring = busy === 'benchmark'
  const exporting = busy === 'benchmark-export'

  useEffect(() => {
    if (measuring) return
    const controller = new AbortController()
    api.get<BenchmarkRecord[]>('/benchmarks', { params: { limit: HISTORY_LIMIT }, signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return
        setRecords(data)
        setLoadFailed(false)
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true)
      })
    return () => controller.abort()
  }, [api, measuring, reload])

  async function measure() {
    if (!gatewayId || !canOperate || outageActive) return
    await perform('benchmark', async (isCurrent) => {
      const { data } = await api.post<BenchmarkRecord>('/benchmark', { gateway_id: gatewayId }, { timeout: 40000 })
      if (!isCurrent()) return
      setRecords((previous) => [data, ...(previous ?? []).filter((item) => item.id !== data.id)].slice(0, HISTORY_LIMIT))
    })
  }

  async function exportCsv() {
    if (!records?.length) return
    await perform('benchmark-export', async (isCurrent) => {
      const { data } = await api.get<Blob>('/benchmarks/export-csv', { responseType: 'blob' })
      if (!isCurrent()) return
      const url = URL.createObjectURL(data)
      const link = document.createElement('a')
      link.href = url
      link.download = 'geoguard-iperf3.csv'
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    })
  }

  const peak = Math.max(1, ...(records ?? []).flatMap(({ upload_mbps, download_mbps }) => [upload_mbps, download_mbps]))
  return <section className="net-card net-full net-benchmark">
    <div className="net-section-head">
      <h3><Gauge aria-hidden="true" />Đo tốc độ tunnel bằng iPerf3</h3>
      <span className={`net-chip ${gatewayId ? 'connected' : 'disconnected'}`}>{gatewayId ?? 'Chưa kết nối'}</span>
    </div>
    <p className="net-hint">iPerf3 tạo lưu lượng TCP tải lên và tải xuống giữa agent và Gateway qua WireGuard.
      Phép đo này khác với lưu lượng đang quan sát và băng thông khả dụng.</p>
    <div className="net-actions">
      <button type="button" className="net-button primary" disabled={!canOperate || !gatewayId || outageActive || Boolean(busy)}
        onClick={() => void measure()}><Play aria-hidden="true" />{measuring ? 'Đang đo…' : 'Chạy iPerf3'}</button>
      <button type="button" className="net-button secondary" disabled={!records?.length || Boolean(busy)}
        onClick={() => void exportCsv()}><Download aria-hidden="true" />{exporting ? 'Đang xuất…' : 'Xuất CSV iPerf3'}</button>
    </div>
    {measuring ? <p role="status" className="net-hint">Đang đo hai chiều. Vui lòng giữ kết nối đến khi hoàn tất.</p>
      : !canOperate ? <p className="net-hint">Tài khoản Viewer có thể xem và xuất lịch sử. Cần quyền Operator hoặc Admin để chạy phép đo.</p>
        : !gatewayId && <p className="net-hint">Kết nối một Gateway trong tab VPN để bắt đầu đo.</p>}
    {loadFailed && <p role="alert" className="net-error">Không tải được lịch sử iPerf3.
      <button type="button" className="net-text-button" disabled={measuring} onClick={() => setReload((value) => value + 1)}>Tải lại</button>
    </p>}
    {!records && !loadFailed && !measuring && <p role="status">Đang tải lịch sử iPerf3…</p>}
    {records?.length === 0 && !loadFailed && !measuring && <p className="net-hint">Chưa có phép đo iPerf3.</p>}
    {!!records?.length && <>
      <p className="net-hint">Tối đa {HISTORY_LIMIT} phép đo gần nhất. Các thanh dùng chung thang {fmt(peak, ' Mbps')}.</p>
      <div className="net-table-wrap">
        <table className="net-table net-benchmark-history" aria-label="Lịch sử đo iPerf3">
          <thead><tr>
            <th>Thời gian</th><th>Gateway</th><th>Upload (Mbps)</th><th>Download (Mbps)</th>
            <th>Thời lượng (ms)</th><th>Gửi lại upload</th><th>Gửi lại download</th>
          </tr></thead>
          <tbody>{records.map((record) => <tr key={record.id}>
            <td>{dateTime(record.measured_at)}</td><td>{record.gateway_id}</td>
            <Rate value={record.upload_mbps} peak={peak} direction="upload" />
            <Rate value={record.download_mbps} peak={peak} direction="download" />
            <td>{fmt(record.duration_ms)}</td><td>{fmt(record.upload_retransmits)}</td><td>{fmt(record.download_retransmits)}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </>}
  </section>
}
