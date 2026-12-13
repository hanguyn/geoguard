import { useState } from 'react'
import axios from 'axios'
import type { Coordinates, EvaluationResult } from '../types'

type AttendanceDemoProps = {
  device: Coordinates
  target: Coordinates
  onResult: (result: EvaluationResult) => void
}

export function AttendanceDemo({ device, target, onResult }: AttendanceDemoProps) {
  const [accuracy, setAccuracy] = useState('10')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function evaluate(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      const { data } = await axios.post<EvaluationResult>('http://127.0.0.1:8000/evaluate', {
        device,
        target,
        accuracy_m: Number(accuracy),
      }, { timeout: 5000 })
      onResult(data)
    } catch {
      setError('Không thể đánh giá vị trí. Hãy kiểm tra kết nối đến backend.')
    } finally {
      setPending(false)
    }
  }

  return (
    <form onSubmit={evaluate}>
      <label>
        Sai số (m)
        <input type="number" required min="0" step="any" value={accuracy}
          onChange={(event) => setAccuracy(event.target.value)} />
      </label>
      <button type="submit" disabled={pending}>{pending ? 'Đang đánh giá…' : 'Đánh giá'}</button>
      {error && <p role="alert">{error}</p>}
    </form>
  )
}