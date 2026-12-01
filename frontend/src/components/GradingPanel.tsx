import { memo, useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { CSSProperties, PointerEvent } from 'react'
import { Activity, Layers, LoaderCircle, RotateCcw, SlidersHorizontal, Upload } from 'lucide-react'
import type { LutInfo } from '../api'
import { curveXs, toneCurvePoints } from '../engine/toneCurve'
import type { VideoHistogram } from '../hooks/useVideoRenderer'
import { clamp } from '../model'
import type { Adjustments } from '../model'
import { LutSwatches } from './LutSwatches'
import type { LoadCube } from './LutSwatches'

interface GradingProps {
  luts: LutInfo[]
  selectedId: string
  intensity: number
  adjustments: Adjustments
  curve: Uint8Array
  histogram: VideoHistogram
  thumbnail?: string
  lutLoading: boolean
  lutUploading: boolean
  loadCube: LoadCube
  onSelect: (id: string) => void
  onUpload: (file: File) => void
  onRemove: (id: string) => Promise<void>
  onIntensity: (value: number) => void
  onAdjust: (changes: Partial<Adjustments>) => void
  onReset: () => void
}

const groups = [
  { name: '色彩', sliders: [
    { name: '色温', key: 'temperature' },
    { name: '色调', key: 'tint' },
    { name: '饱和度', key: 'saturation' },
  ] },
  { name: '基础', sliders: [
    { name: '曝光', key: 'exposure' },
    { name: '对比度', key: 'contrast' },
  ] },
  { name: '分区', sliders: [
    { name: '高光', key: 'highlights' },
    { name: '阴影', key: 'shadows' },
    { name: '白色色阶', key: 'whites' },
    { name: '黑色色阶', key: 'blacks' },
  ] },
] as const

const formatValue = (value: number) => value > 0 ? `+${value}` : String(value)

function GradeSlider({ name, value, onChange, tone, intensity = false, disabled = false }: {
  name: string
  value: number
  onChange: (value: number) => void
  tone?: 'temperature' | 'tint'
  intensity?: boolean
  disabled?: boolean
}) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const edit = useRef<HTMLButtonElement>(null)
  const restoreFocus = useRef(false)
  const editing = useRef(false)
  const [draft, setDraft] = useState<string | null>(null)
  const min = intensity ? 0 : -100
  const reset = intensity ? 100 : 0
  const percent = intensity ? value : (value + 100) / 2
  const modified = !disabled && value !== reset

  useLayoutEffect(() => {
    if (draft !== null && document.activeElement !== input.current) {
      input.current?.focus()
      input.current?.select()
    } else if (draft === null && restoreFocus.current) {
      restoreFocus.current = false
      edit.current?.focus()
    }
  }, [draft])

  function finish(commit: boolean, focus: boolean, value: number) {
    if (!editing.current) return
    editing.current = false
    restoreFocus.current = focus
    setDraft(null)
    if (commit && Number.isFinite(value)) onChange(clamp(value, min, 100))
  }

  return (
    <div className={`adjustment-row${intensity ? ' strength-row' : ''}`} onDoubleClick={() => {
      if (!disabled) onChange(reset)
    }}>
      <div className="slider-label">
        <label htmlFor={id}>{name}</label>
        {draft === null ? (
          <button type="button" className="slider-value" ref={edit} disabled={disabled}
            aria-label={`输入${name}数值，当前 ${intensity ? `${value}%` : value}`}
            onDoubleClick={event => event.stopPropagation()}
            onClick={() => { editing.current = true; setDraft(String(value)) }}>
            <output htmlFor={id} data-modified={modified || undefined} aria-live="off">
              {intensity ? `${value}%` : formatValue(value)}
            </output>
          </button>
        ) : (
          <input ref={input} className="slider-number" type="number" min={min} max={100} step="any"
            aria-label={`${name}数值`} value={draft}
            onChange={event => setDraft(event.currentTarget.value)}
            onBlur={event => finish(true, false, event.currentTarget.valueAsNumber)}
            onDoubleClick={event => event.stopPropagation()}
            onKeyDown={event => {
              event.stopPropagation()
              if (event.key !== 'Enter' && event.key !== 'Escape') return
              event.preventDefault()
              finish(event.key === 'Enter', true, event.currentTarget.valueAsNumber)
            }} />
        )}
      </div>
      <input id={id} className={`grade-slider${intensity ? '' : ' centered'}`} data-tone={tone}
        type="range" min={min} max={100} step="any" value={value} disabled={disabled}
        title={`${name} · 双击重置`}
        style={{
          '--from': `${intensity ? 0 : Math.min(50, percent)}%`,
          '--to': `${intensity ? percent : Math.max(50, percent)}%`,
        } as CSSProperties}
        onChange={event => onChange(Math.round(event.currentTarget.valueAsNumber))} />
    </div>
  )
}

const knots = [
  { name: '黑色色阶', keys: ['blacks'], scale: 0.1 },
  { name: '阴影', keys: ['shadows'], scale: 0.15 },
  { name: '中间调', keys: ['shadows', 'highlights'], scale: 0.1 },
  { name: '高光', keys: ['highlights'], scale: 0.15 },
  { name: '白色色阶', keys: ['whites'], scale: 0.1 },
] as const

const Histogram = memo(function Histogram({ histogram }: { histogram: VideoHistogram }) {
  const bins = useSyncExternalStore(histogram.subscribe, histogram.read)
  if (!bins) return null
  const path = Array.from(bins, (bin, index) => {
    const x = 10 + 220 * index / bins.length
    const y = 88 - 73 * bin / 255
    return `H${x}V${y}H${10 + 220 * (index + 1) / bins.length}`
  }).join('')
  return <path className="curve-histogram" d={`M10 88${path}V88Z`} />
})

const CurvePlot = memo(function CurvePlot({ curve, adjustments, onAdjust, histogram }: Pick<GradingProps,
  'curve' | 'adjustments' | 'onAdjust' | 'histogram'>) {
  const [active, setActive] = useState<number | null>(null)
  const plot = useRef<SVGSVGElement>(null)
  const drag = useRef<{ index: number; pointer: number; y: number; values: Adjustments; pixelsPerUnit: number } | null>(null)
  const ys = toneCurvePoints(adjustments)
  const path = Array.from({ length: 64 }, (_, index) => {
    const sample = Math.round(index / 63 * 255)
    return `${index === 0 ? 'M' : 'L'}${10 + 220 * sample / 255} ${88 - 78 * curve[sample] / 255}`
  }).join(' ')

  function changeKnot(index: number, values: Adjustments, delta: number, reset = false) {
    const changes: Partial<Adjustments> = {}
    for (const key of knots[index].keys) changes[key] = reset ? 0 : clamp(values[key] + delta, -100, 100)
    onAdjust(changes)
  }

  function move(event: PointerEvent<SVGGElement>) {
    const moving = drag.current
    if (moving?.pointer !== event.pointerId) return
    changeKnot(moving.index, moving.values, Math.round((moving.y - event.clientY) / moving.pixelsPerUnit))
  }

  function end(event: PointerEvent<SVGGElement>) {
    if (drag.current?.pointer !== event.pointerId) return
    if (event.type === 'pointerup') move(event)
    drag.current = null
    if (event.pointerType !== 'mouse') setActive(null)
  }

  function readout(index: number) {
    const { keys } = knots[index]
    return keys.length === 1 ? formatValue(adjustments[keys[0]]) :
      `阴影 ${formatValue(adjustments.shadows)} · 高光 ${formatValue(adjustments.highlights)}`
  }

  return (
    <div className="curve-editor">
      <svg ref={plot} className="curve-plot" viewBox="0 0 240 98" role="group" aria-label="五点色调曲线">
        <Histogram histogram={histogram} />
        <path d="M10 10H230 M10 29.5H230 M10 49H230 M10 68.5H230 M10 88H230 M10 10V88 M65 10V88 M120 10V88 M175 10V88 M230 10V88"
          stroke="var(--line)" fill="none" />
        <path d="M10 88L230 10" stroke="var(--dim)" strokeDasharray="3 4" fill="none" />
        <path d={path} stroke="var(--accent)" fill="none" strokeWidth="1.7" />
        {ys.map((value, index) => {
          const { name, keys, scale } = knots[index]
          const numericValue = keys.reduce<number>((sum, key) => sum + adjustments[key], 0) / keys.length
          return (
            <g key={name} className="curve-knot" data-active={active === index || undefined}
              transform={`translate(${10 + 220 * curveXs[index]} ${88 - 78 * value})`}
              role="slider" tabIndex={0} aria-label={name} aria-orientation="vertical" aria-valuemin={-100} aria-valuemax={100}
              aria-valuenow={numericValue} aria-valuetext={readout(index)}
              onPointerEnter={() => setActive(index)}
              onPointerLeave={() => { if (!drag.current) setActive(null) }}
              onFocus={() => setActive(index)} onBlur={() => setActive(null)}
              onPointerDown={event => {
                if (event.button !== 0 || drag.current) return
                const svgScale = plot.current?.getScreenCTM()?.d ?? 1
                event.currentTarget.setPointerCapture(event.pointerId)
                drag.current = { index, pointer: event.pointerId, y: event.clientY, values: adjustments,
                  pixelsPerUnit: 78 * svgScale * scale / 100 }
              }}
              onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}
              onDoubleClick={() => changeKnot(index, adjustments, 0, true)}
              onKeyDown={event => {
                if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
                  event.preventDefault()
                  event.stopPropagation()
                  const step = event.shiftKey ? 10 : 1
                  changeKnot(index, adjustments, event.key === 'ArrowUp' ? step : -step)
                } else if (event.key === 'Home' || event.key === 'End') {
                  event.preventDefault()
                  event.stopPropagation()
                  changeKnot(index, adjustments, event.key === 'Home' ? -200 : 200)
                }
              }}>
              <circle r="10" fill="transparent" />
              <circle className="curve-knot-dot" r="3" />
            </g>
          )
        })}
      </svg>
      {active !== null && <div className="curve-readout" aria-hidden="true">
        {knots[active].name} <span>{readout(active)}</span>
      </div>}
    </div>
  )
})

export const GradingPanel = memo(function GradingPanel(props: GradingProps) {
  const fileInput = useRef<HTMLInputElement>(null)
  const { adjustments, onAdjust } = props
  const selected = props.luts.find(lut => lut.id === props.selectedId)
  const builtin = selected?.builtin
  return (
    <aside className="grading-panel panel" aria-label="调色面板">
      <header className="panel-heading">
        <h2><SlidersHorizontal size={16} /> 调色</h2>
        <button className="text-button" onClick={props.onReset} title="重置 LUT 强度和全部调整">
          <RotateCcw size={13} /> 全部重置
        </button>
      </header>

      <section className="grading-section lut-section">
        <div className="grading-section-title">
          <h3><Layers size={14} /> 3D LUT</h3>
          <div className="lut-actions">
            {props.lutLoading && <LoaderCircle className="spin" size={13} role="status" aria-label="正在载入 LUT" />}
            <button className="small-button" onClick={() => fileInput.current?.click()} disabled={props.lutUploading}>
              {props.lutUploading ? <LoaderCircle className="spin" size={13} /> : <Upload size={13} />} 导入 .cube
            </button>
          </div>
          <input ref={fileInput} hidden type="file" accept=".cube" aria-label="上传 .cube LUT" onChange={event => {
            const file = event.currentTarget.files?.[0]
            event.currentTarget.value = ''
            if (file) props.onUpload(file)
          }} />
        </div>
        <LutSwatches luts={props.luts} selectedId={props.selectedId} thumbnail={props.thumbnail}
          loadCube={props.loadCube} onSelect={props.onSelect} onRemove={props.onRemove} />
        {selected && <p className="lut-details">{selected.size}³ · {selected.description}</p>}
        {builtin && <p className="lut-details">
          {builtin.input_color_space} ·{' '}
          <a className="underline" href={builtin.source_url} target="_blank" rel="noreferrer">{builtin.upstream} {builtin.version}</a>
          {' · '}
          <a className="underline" href={builtin.license_url} target="_blank" rel="noreferrer">{builtin.license}</a>
        </p>}
        <GradeSlider name="LUT 强度" value={props.intensity} onChange={props.onIntensity} intensity disabled={!props.selectedId} />
      </section>

      {groups.map(({ name, sliders }) => {
        const modified = sliders.some(({ key }) => adjustments[key] !== 0)
        return (
          <section className="grading-section" key={name}>
            <div className="grading-section-title adjustment-heading">
              <h3>{name}</h3>
              {modified && <button className="icon-button reset-group" type="button" aria-label={`重置${name}`}
                title={`重置${name}`} onClick={() => onAdjust(Object.fromEntries(sliders.map(({ key }) => [key, 0])))}>
                <RotateCcw size={13} />
              </button>}
            </div>
            {sliders.map(({ name, key }) => <GradeSlider key={key} name={name} value={adjustments[key]}
              tone={key === 'temperature' || key === 'tint' ? key : undefined} onChange={value => onAdjust({ [key]: value })} />)}
          </section>
        )
      })}

      <section className="grading-section curve-section">
        <h3><Activity size={15} /> 色调曲线</h3>
        <CurvePlot curve={props.curve} adjustments={adjustments} onAdjust={onAdjust} histogram={props.histogram} />
      </section>
    </aside>
  )
})
