export type Adjustments = Record<
  'temperature' | 'tint' | 'saturation' | 'exposure' | 'contrast' | 'highlights' | 'shadows' | 'whites' | 'blacks',
  number
>

export const neutralAdjustments: Adjustments = {
  temperature: 0,
  tint: 0,
  saturation: 0,
  exposure: 0,
  contrast: 0,
  highlights: 0,
  shadows: 0,
  whites: 0,
  blacks: 0,
}

export interface Selection {
  inPoint: number
  outPoint: number
  coverTime: number
}

export type OutputFormat = 'apple' | 'samsung'
export type WorkspaceMode = 'edit' | 'live'

export const cleanExportName = (name: string) => name.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 120) || 'IMG_0001'

export function exportFilename(name: string, format: OutputFormat) {
  const clean = cleanExportName(name)
  if (format === 'apple') return `${clean}.zip`
  return `${clean.startsWith('MV') ? '' : 'MV'}${clean}.jpg`
}

export function exportVideoDimensions(width: number, height: number, format: OutputFormat) {
  const scale = format === 'samsung' ? Math.min(1, 1920 / Math.max(width, height)) : 1
  return [width, height].map(dimension => Math.max(2, 2 * Math.floor(Math.round(dimension * scale) / 2)))
}

export const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value))

export function isValidSelection({ inPoint, outPoint, coverTime }: Selection, duration: number) {
  return Number.isFinite(duration) && 0 <= inPoint && inPoint < outPoint && outPoint <= duration &&
    inPoint <= coverTime && coverTime <= outPoint
}

export function timecode(seconds: number) {
  const hundredths = Math.max(0, Math.round(seconds * 100))
  const minutes = Math.floor(hundredths / 6000)
  const wholeSeconds = Math.floor(hundredths / 100) % 60
  return `${String(minutes).padStart(2, '0')}:${String(wholeSeconds).padStart(2, '0')}.${String(hundredths % 100).padStart(2, '0')}`
}
