import { useEffect, useState } from 'react'
import axios from 'axios'
import { Download, Trash2 } from 'lucide-react'
import { API } from '../location'
import type { EvaluationResult } from '../types'
import './verification.css'

const meters = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })
const time = new Intl.DateTimeFormat('vi-VN', { dateStyle: 'short', timeStyle: 'medium' })

export function ResultTable({ revision }: { revision: number }) {
  const [open, setOpen] = useState(false)
  const [reload, setReload] = useState(0)
  const [results, setResults] = useState<EvaluationResult[] | null>(null)
  const [error, setError] = useState('')
  const [clearError, setClearError] = useState('')
  const [clearing, setClearing] = useState(false)

  useEffect(() => {
    if (!open || clearing) return
    const controller = new AbortController()
    axios.get<EvaluationResult[]>(`${API}/api/results`, {
      timeout: 5000, signal: controller.signal,
    }).then(({ data }) => {
      setResults(data)
      setError('')
    }).catch(() => {
      if (!controller.signal.aborted) setError('Không tải được lịch sử đánh giá.')
    })
    return () => controller.abort()
  }, [open, revision, reload, clearing])

  async function clearHistory() {
    if (clearing || !window.confirm('Xóa vĩnh viễn toàn bộ lịch sử đánh giá GeoGuard?')) return
    setClearing(true)
    setClearError('')
    try {
      await axios.delete(`${API}/api/results`, { timeout: 5000 })
      setResults([])
    } catch {
      setClearError('Không xóa được lịch sử đánh giá.')
    } finally {
      setClearing(false)
    }
  }

  return (
    <details className="panel-card result-history" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Bảng kết quả &amp; Xuất CSV</summary>
      <div className="history-actions">
        <a className="button secondary" href={`${API}/api/results/export-csv`} download="geoguard-results.csv">
          <Download aria-hidden="true" />Xuất CSV
        </a>
        <button className="button secondary" type="button" disabled={clearing || !results?.length}
          onClick={clearHistory}><Trash2 aria-hidden="true" />Xóa lịch sử</button>
      </div>
      {error && <div className="notice" role="alert">{error}{' '}
        <button type="button" onClick={() => setReload((value) => value + 1)}>Tải lại</button>
      </div>}
      {clearError && <p className="notice" role="alert">{clearError}</p>}
      {!results && !error && <p role="status">Đang tải lịch sử…</p>}
      {results?.length === 0 && <p>Chưa có kết quả đánh giá.</p>}
      {!!results?.length && (
        <ol className="history-list">
          {results.map((result) => (
            <li key={result.id}>
              <div className="history-heading">
                <strong>Ca #{result.id}</strong>
                <time dateTime={result.created_at}>{time.format(new Date(result.created_at))}</time>
              </div>
              <p>{result.source_label}</p>
              <p>d = {meters.format(result.distance_m)} m · a = {
                result.accuracy_m === null ? 'chưa nhập' : `${meters.format(result.accuracy_m)} m`
              }</p>
              <div className="verification-result" data-status={result.status}>
                <strong>{result.status}</strong>
                <p>{result.reason}</p>
              </div>
              {result.geoip_warning && <p className="geoip-warning">{result.geoip_warning}</p>}
            </li>
          ))}
        </ol>
      )}
    </details>
  )
}
