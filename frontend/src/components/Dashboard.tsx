import { useEffect, useState } from 'react'
import axios from 'axios'
import { BarChart3, RefreshCw, ShieldAlert } from 'lucide-react'
import { API } from '../location'
import type { EvaluationResult } from '../types'
import './dashboard.css'

const numberFormat = new Intl.NumberFormat('vi-VN')
const decimalFormat = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 })

const outcomes = [
  { status: 'Trong vùng', tone: 'inside' },
  { status: 'Ngoài vùng', tone: 'outside' },
  { status: 'Cần xác minh', tone: 'review' },
] as const

type Scope = 'all' | 'recent'

type Snapshot = {
  rows: EvaluationResult[] | null
  key: string
  error: string
}

function formatDistance(distance: number) {
  return distance >= 1000
    ? `${decimalFormat.format(distance / 1000)} km`
    : `${decimalFormat.format(distance)} m`
}

function summarize(rows: EvaluationResult[]) {
  const distances = rows.map(({ distance_m }) => distance_m).sort((a, b) => a - b)
  const total = rows.length
  const middle = Math.floor(total / 2)
  const median = total % 2 ? distances[middle] : (distances[middle - 1] + distances[middle]) / 2

  return {
    total,
    warnings: rows.filter(({ geoip_warning }) => Boolean(geoip_warning)).length,
    distribution: outcomes.map((outcome) => ({
      ...outcome,
      count: rows.filter(({ status }) => status === outcome.status).length,
    })),
    minDistance: distances[0],
    maxDistance: distances[total - 1],
    averageDistance: distances.reduce((sum, distance) => sum + distance, 0) / total,
    median,
  }
}

export function Dashboard({ revision, active }: { revision: number; active: boolean }) {
  const [reload, setReload] = useState(0)
  const [scope, setScope] = useState<Scope>('all')
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const requestKey = `${revision}:${reload}`

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    axios.get<EvaluationResult[]>(`${API}/api/results`, {
      timeout: 5000,
      signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) setSnapshot({ rows: data, key: requestKey, error: '' })
    }).catch(() => {
      if (!controller.signal.aborted) setSnapshot((previous) => ({
        rows: previous?.rows ?? null, key: requestKey, error: 'Không tải được thống kê từ máy chủ.',
      }))
    })
    return () => controller.abort()
  }, [active, requestKey])

  const loading = active && snapshot?.key !== requestKey
  const rows = snapshot?.rows
  const selectedRows = scope === 'recent' ? rows?.slice(0, 10) : rows
  const stats = selectedRows?.length ? summarize(selectedRows) : null

  return (
    <div className="dashboard" aria-busy={loading}>
      <section className="panel-card dashboard-head">
        <div className="card-heading">
          <span className="feature-icon dashboard-icon"><BarChart3 aria-hidden="true" /></span>
          <h2>Dashboard thống kê</h2>
          <button type="button" className="button secondary dashboard-refresh" onClick={() => setReload((value) => value + 1)}
            disabled={loading}><RefreshCw aria-hidden="true" />Tải lại</button>
        </div>
        <label>
          Phạm vi thống kê
          <select value={scope} onChange={(event) => setScope(event.target.value as Scope)}>
            <option value="all">Toàn bộ lịch sử</option>
            <option value="recent">10 ca gần nhất</option>
          </select>
        </label>
        {loading && <p className="hint" role="status">Đang cập nhật thống kê…</p>}
        {snapshot?.error && <p className="notice" role="alert">{snapshot.error}
          {rows && ' Đang hiển thị dữ liệu từ lần tải gần nhất.'}</p>}
        {selectedRows?.length === 0 && <p className="dashboard-empty">Chưa có ca đánh giá. Chạy một ca kiểm thử để bắt đầu thống kê.</p>}
      </section>

      {stats && <>
        <section className="dashboard-metrics" aria-label="Tổng quan ca kiểm thử">
          <div className="panel-card dashboard-metric">
            <span>Tổng số ca</span>
            <strong>{numberFormat.format(stats.total)}</strong>
          </div>
          <div className="panel-card dashboard-metric dashboard-warning">
            <span><ShieldAlert aria-hidden="true" />Cảnh báo GeoIP</span>
            <strong>{numberFormat.format(stats.warnings)} <small>/ {numberFormat.format(stats.total)} ca</small></strong>
          </div>
        </section>

        <section className="panel-card dashboard-chart" aria-labelledby="dashboard-outcomes">
          <h3 id="dashboard-outcomes">Phân bố kết quả xét vùng</h3>
          <ul className="dashboard-bars">
            {stats.distribution.map(({ status, tone, count }) => {
              const ratio = count / stats.total * 100
              return (
                <li key={status} data-tone={tone}>
                  <div className="dashboard-bar-caption">
                    <span><i aria-hidden="true" />{status}</span>
                    <strong>{numberFormat.format(count)} <small>({decimalFormat.format(ratio)}%)</small></strong>
                  </div>
                  <div className="dashboard-bar-track" aria-hidden="true">
                    <span style={{ width: `${ratio}%` }} />
                  </div>
                </li>
              )
            })}
          </ul>
          <p className="hint">Cảnh báo GeoIP được tính riêng và không thay đổi kết quả xét vùng.</p>
        </section>

        <section className="panel-card dashboard-distances" aria-labelledby="dashboard-distances">
          <h3 id="dashboard-distances">Khoảng cách từ điểm đến tâm vùng</h3>
          <dl>
            <div><dt>Nhỏ nhất</dt><dd>{formatDistance(stats.minDistance)}</dd></div>
            <div><dt>Lớn nhất</dt><dd>{formatDistance(stats.maxDistance)}</dd></div>
            <div><dt>Trung bình</dt><dd>{formatDistance(stats.averageDistance)}</dd></div>
            <div><dt>Trung vị</dt><dd>{formatDistance(stats.median)}</dd></div>
          </dl>
        </section>
      </>}
    </div>
  )
}
