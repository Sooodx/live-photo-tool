import { clamp } from '../model.ts'
import type { Adjustments } from '../model.ts'

type ColorControls = Pick<Adjustments, 'temperature' | 'tint' | 'saturation'>

export const rec709 = [0.2126, 0.7152, 0.0722] as const

export function colorMatrix({ temperature, tint, saturation }: ColorControls) {
  const t = clamp(temperature / 100, -1, 1)
  const m = clamp(tint / 100, -1, 1)
  const gains = [2 ** (0.35 * t + 0.12 * m), 2 ** (-0.24 * m), 2 ** (-0.35 * t + 0.12 * m)]
  const luma = rec709.reduce((sum, weight, channel) => sum + weight * gains[channel], 0)
  const s = clamp(1 + saturation / 100, 0, 2)

  // Scale each column of the saturation matrix by its normalized white balance gain.
  return rec709.map((_, row) => rec709.map((weight, column) => {
    const coefficient = weight * (1 - s) + (row === column ? s : 0)
    return Number(clamp(coefficient * (gains[column] / luma), -2, 2).toFixed(6))
  }))
}

export function webglColorMatrix(controls: ColorControls) {
  const [r, g, b] = colorMatrix(controls)
  return new Float32Array([r[0], g[0], b[0], r[1], g[1], b[1], r[2], g[2], b[2]])
}
