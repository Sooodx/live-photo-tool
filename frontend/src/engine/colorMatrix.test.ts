import assert from 'node:assert/strict'
import test from 'node:test'
import { neutralAdjustments } from '../model.ts'
import { colorMatrix, rec709, webglColorMatrix } from './colorMatrix.ts'

test('neutral controls produce the identity matrix', () => {
  assert.deepEqual(colorMatrix(neutralAdjustments), [[1, 0, 0], [0, 1, 0], [0, 0, 1]])
})

test('warming and cooling reverse the red-to-blue gain while preserving gray luma', () => {
  const warm = colorMatrix({ temperature: 65, tint: 0, saturation: 0 })
  const cool = colorMatrix({ temperature: -65, tint: 0, saturation: 0 })
  assert.ok(warm[0][0] > warm[2][2])
  assert.ok(cool[0][0] < cool[2][2])
  assert.ok(Math.abs(warm[0][0] / warm[2][2] - cool[2][2] / cool[0][0]) < 0.000002)

  for (const temperature of [-85, 0, 85]) {
    const matrix = colorMatrix({ temperature, tint: 45, saturation: 30 })
    const luma = matrix.reduce((sum, row, channel) =>
      sum + rec709[channel] * row.reduce((gray, coefficient) => gray + coefficient * 0.5, 0), 0)
    assert.ok(Math.abs(luma - 0.5) < 0.000001)
  }
})

test('minimum saturation yields the same Rec.709 gray in every output channel', () => {
  assert.deepEqual(colorMatrix({ ...neutralAdjustments, saturation: -100 }), [rec709, rec709, rec709])
  const balanced = colorMatrix({ temperature: 50, tint: -35, saturation: -100 })
  assert.deepEqual(balanced[0], balanced[1])
  assert.deepEqual(balanced[1], balanced[2])
})

test('out-of-range inputs clamp and matrix coefficients saturate at two', () => {
  const limits = colorMatrix({ temperature: 100, tint: 100, saturation: 100 })
  assert.deepEqual(colorMatrix({ temperature: 300, tint: 220, saturation: 180 }), limits)
  assert.equal(limits[0][0], 2)
  assert.deepEqual(colorMatrix({ temperature: -300, tint: -220, saturation: -180 }),
    colorMatrix({ temperature: -100, tint: -100, saturation: -100 }))
})

test('non-neutral coefficients match the export formula and pack by column for WebGL', () => {
  const controls = { temperature: 30, tint: -40, saturation: 25 }
  const [r, g, b] = colorMatrix(controls)
  // Row-major coefficients produced by the backend FFmpeg filter for these controls.
  assert.deepEqual([r, g, b], [
    [1.185215, -0.181914, -0.015453],
    [-0.052633, 1.089853, -0.015453],
    [-0.052633, -0.181914, 1.054712],
  ])
  assert.deepEqual(webglColorMatrix(controls),
    Float32Array.of(r[0], g[0], b[0], r[1], g[1], b[1], r[2], g[2], b[2]))
})
