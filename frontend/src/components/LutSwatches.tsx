import { memo, useEffect, useRef, useState } from 'react'
import { Trash2 } from 'lucide-react'
import type { LutInfo } from '../api'
import type { CubeLut } from '../engine/cubeParser'
import { clamp } from '../model'

const WIDTH = 80
const HEIGHT = 45

function renderSwatch(image: HTMLImageElement, lut: CubeLut) {
  const canvas = document.createElement('canvas')
  canvas.width = WIDTH
  canvas.height = HEIGHT
  const context = canvas.getContext('2d')
  if (!context) throw new Error('无法绘制 LUT 预览')
  const scale = Math.max(WIDTH / image.naturalWidth, HEIGHT / image.naturalHeight)
  const width = image.naturalWidth * scale
  const height = image.naturalHeight * scale
  context.drawImage(image, (WIDTH - width) / 2, (HEIGHT - height) / 2, width, height)
  const pixels = context.getImageData(0, 0, WIDTH, HEIGHT)
  const { size, domainMin, domainMax, rgba32f } = lut
  const low = [0, 0, 0]
  const high = [0, 0, 0]
  const weight = [0, 0, 0]
  const strides = [4, 4 * size, 4 * size * size]
  const domainScale = domainMax.map((max, channel) => (size - 1) / (max - domainMin[channel]))

  for (let pixel = 0; pixel < pixels.data.length; pixel += 4) {
    for (let channel = 0; channel < 3; channel++) {
      const input = pixels.data[pixel + channel] / 255
      const coordinate = clamp((input - domainMin[channel]) * domainScale[channel], 0, size - 1)
      const lower = Math.floor(coordinate)
      low[channel] = lower * strides[channel]
      high[channel] = Math.min(lower + 1, size - 1) * strides[channel]
      weight[channel] = coordinate - lower
    }
    const [r0, g0, b0] = low
    const [r1, g1, b1] = high
    const [wr, wg, wb] = weight
    for (let channel = 0; channel < 3; channel++) {
      const nearLow = rgba32f[r0 + g0 + b0 + channel] * (1 - wr) + rgba32f[r1 + g0 + b0 + channel] * wr
      const nearHigh = rgba32f[r0 + g1 + b0 + channel] * (1 - wr) + rgba32f[r1 + g1 + b0 + channel] * wr
      const farLow = rgba32f[r0 + g0 + b1 + channel] * (1 - wr) + rgba32f[r1 + g0 + b1 + channel] * wr
      const farHigh = rgba32f[r0 + g1 + b1 + channel] * (1 - wr) + rgba32f[r1 + g1 + b1 + channel] * wr
      const near = nearLow * (1 - wg) + nearHigh * wg
      const far = farLow * (1 - wg) + farHigh * wg
      pixels.data[pixel + channel] = 255 * (near * (1 - wb) + far * wb)
    }
  }
  context.putImageData(pixels, 0, 0)
  return canvas.toDataURL('image/jpeg', 0.86)
}

export type LoadCube = (url: string) => Promise<CubeLut> | undefined

function createSwatchCache(loadCube: LoadCube) {
  const previews = new Map<string, Promise<string>>()
  let cover: { url: string; image: Promise<HTMLImageElement> } | undefined

  return (thumbnail: string, cubeUrl: string) => {
    const key = JSON.stringify([thumbnail, cubeUrl])
    const cached = previews.get(key)
    if (cached) return cached
    if (cover?.url !== thumbnail) {
      const image = new Image()
      image.src = thumbnail
      cover = { url: thumbnail, image: image.decode().then(() => image) }
    }

    const preview = Promise.all([cover.image, loadCube(cubeUrl)]).then(([image, lut]) => {
      if (!lut) throw new Error('LUT 预览暂不可用')
      return renderSwatch(image, lut)
    })
    if (previews.size >= 48) previews.delete(previews.keys().next().value!)
    previews.set(key, preview)
    void preview.catch(() => {
      if (previews.get(key) === preview) previews.delete(key)
    })
    return preview
  }
}

interface SwatchProps {
  lut?: LutInfo
  thumbnail?: string
  selected: boolean
  onSelect: (id: string) => void
  onRemove: (id: string) => Promise<void>
  preview: ReturnType<typeof createSwatchCache>
}

const Swatch = memo(function Swatch({ lut, thumbnail, selected, onSelect, onRemove, preview }: SwatchProps) {
  const ref = useRef<HTMLDivElement>(null)
  const [visible, setVisible] = useState(false)
  const [image, setImage] = useState<{ thumbnail: string; source: string }>()
  const [removing, setRemoving] = useState(false)
  const id = lut?.id ?? ''
  const name = lut?.name ?? '原片'
  const rawUrl = lut?.raw_url

  useEffect(() => {
    const card = ref.current
    if (!card || !rawUrl) return
    if (typeof IntersectionObserver === 'undefined') {
      setVisible(true)
      return
    }
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting))
    observer.observe(card)
    return () => observer.disconnect()
  }, [rawUrl])

  useEffect(() => {
    if (!visible || !thumbnail || !rawUrl || image?.thumbnail === thumbnail) return
    let current = true
    // Give the editor a chance to paint and handle input before sampling a new thumbnail.
    const timer = window.setTimeout(() => {
      void preview(thumbnail, rawUrl).then(source => {
        if (current) setImage({ thumbnail, source })
      }).catch(() => undefined)
    }, 80)
    return () => { current = false; window.clearTimeout(timer) }
  }, [visible, thumbnail, rawUrl, preview, image])

  async function remove() {
    if (removing || !window.confirm(`删除自定义 LUT「${name}」？`)) return
    setRemoving(true)
    try {
      await onRemove(id)
    } finally {
      setRemoving(false)
    }
  }

  const src = rawUrl ? image?.source : thumbnail
  return (
    <div className={`lut-swatch${lut ? '' : ' lut-original'}`} ref={ref}>
      <button type="button" className="lut-choice" aria-pressed={selected} title={name}
        disabled={removing} onClick={() => onSelect(id)}>
        <span className="lut-thumbnail">{src && <img src={src} alt="" decoding="async" />}</span>
        <span className="lut-name">{name}</span>
      </button>
      {lut?.source === 'custom' && <button type="button" className="lut-delete" title={`删除 ${name}`}
        aria-label={`删除 LUT ${name}`} disabled={removing} onClick={() => { void remove() }}><Trash2 size={13} /></button>}
    </div>
  )
})

export const LutSwatches = memo(function LutSwatches({ luts, selectedId, thumbnail, loadCube, onSelect, onRemove }: {
  luts: LutInfo[]
  selectedId: string
  thumbnail?: string
  loadCube: LoadCube
  onSelect: SwatchProps['onSelect']
  onRemove: SwatchProps['onRemove']
}) {
  const [preview] = useState(() => createSwatchCache(loadCube))
  const builtin = luts.filter(lut => lut.source === 'builtin')
  const personal = luts.filter(lut => lut.source !== 'builtin')
  const common = { thumbnail, preview, onSelect, onRemove }
  return (
    <div className="lut-swatches" role="group" aria-label="选择 LUT">
      <Swatch {...common} selected={!selectedId} />
      {builtin.length > 0 && <div className="lut-group" role="group" aria-label="内置风格 LUT">
        <h4>内置风格 LUT</h4>
        <div className="lut-grid">{builtin.map(lut =>
          <Swatch {...common} key={lut.id} lut={lut} selected={selectedId === lut.id} />)}
        </div>
      </div>}
      {personal.length > 0 && <div className="lut-group" role="group" aria-label="我的 LUT">
        <h4>我的 LUT</h4>
        <div className="lut-grid">{personal.map(lut =>
          <Swatch {...common} key={lut.id} lut={lut} selected={selectedId === lut.id} />)}
        </div>
      </div>}
    </div>
  )
})
