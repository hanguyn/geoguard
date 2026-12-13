import type { Coordinates } from '../types'

type GeoSimulatorProps = {
  sample: Coordinates
  target: Coordinates
  onChange: (coordinates: Coordinates) => void
}

export function GeoSimulator({ sample, target, onChange }: GeoSimulatorProps) {
  return (
    <fieldset>
      <legend>Vị trí thiết bị</legend>
      <div className="actions">
        <button type="button" onClick={() => onChange(sample)}>Hà Nội</button>
        <button type="button" onClick={() => onChange(target)}>Tại điểm đích</button>
        <button type="button" onClick={() => onChange({ ...target, latitude: target.latitude + 0.00085 })}>
          Sát ranh giới
        </button>
      </div>
    </fieldset>
  )
}