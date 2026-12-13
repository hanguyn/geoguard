import { useState } from 'react'
import { MapPin } from 'lucide-react'
import { AttendanceDemo } from './components/AttendanceDemo'
import { GeoSimulator } from './components/GeoSimulator'
import { MapView } from './components/MapView'
import { ResultTable } from './components/ResultTable'
import type { EvaluationResult } from './types'
import 'leaflet/dist/leaflet.css'
import './App.css'

const sampleDevice = { latitude: 21.0285, longitude: 105.8542 }
const target = { latitude: 10.7546, longitude: 106.6830 }

export default function App() {
  const [device, setDevice] = useState(sampleDevice)
  const [results, setResults] = useState<EvaluationResult[]>([])

  return (
    <main>
      <h1>GeoGuard</h1>
      <p className="destination"><MapPin size={18} aria-hidden="true" /> 139 Cao Đạt, Q5, TP.HCM</p>
      <MapView device={device} target={target} />
      <GeoSimulator sample={sampleDevice} target={target} onChange={setDevice} />
      <p>Tọa độ thiết bị ({device.latitude.toFixed(5)}, {device.longitude.toFixed(5)})</p>
      <AttendanceDemo
        device={device}
        target={target}
        onResult={(result) => setResults((current) => [result, ...current])}
      />
      <ResultTable results={results} />
    </main>
  )
}