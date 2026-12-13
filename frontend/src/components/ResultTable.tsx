import type { EvaluationResult } from '../types'

const meters = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 2 })

export function ResultTable({ results }: { results: EvaluationResult[] }) {
  if (!results.length) return <p>Chưa có kết quả đánh giá.</p>

  return (
    <table>
      <caption>Kết quả đánh giá</caption>
      <thead>
        <tr><th scope="col">Khoảng cách</th><th scope="col">Bán kính</th><th scope="col">Kết quả</th></tr>
      </thead>
      <tbody>
        {results.map((result, index) => (
          <tr key={results.length - index}>
            <td>{meters.format(result.distance_m)} m</td>
            <td>{meters.format(result.radius_m)} m</td>
            <td>{result.status}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}