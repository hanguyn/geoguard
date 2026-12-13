import type { CoordinateInput } from '../types'

export function CoordinateFields({ input, onInput }: {
  input: CoordinateInput
  onInput: (input: CoordinateInput) => void
}) {
  return <>
    <label>
      Vĩ độ (Lat)
      <input required type="number" min="-90" max="90" step="any" value={input.latitude}
        onChange={(event) => onInput({ ...input, latitude: event.currentTarget.value })} />
    </label>
    <label>
      Kinh độ (Lon)
      <input required type="number" min="-180" max="180" step="any" value={input.longitude}
        onChange={(event) => onInput({ ...input, longitude: event.currentTarget.value })} />
    </label>
  </>
}
