import { useRef, useState, useSyncExternalStore } from 'react'
import type { CSSProperties, PointerEvent, ReactNode, RefObject } from 'react'
import { Aperture, ChevronsLeftRight, Columns2, Film, Pause, Play, Repeat2, RotateCcw, Split, Volume2, VolumeX } from 'lucide-react'
import type { SessionInfo } from '../api'
import type { VideoClock } from '../hooks/useVideoScrubber'
import { clamp, timecode } from '../model'

interface ViewportProps {
  info: SessionInfo
  clock: VideoClock
  canvasRef: RefObject<HTMLCanvasElement | null>
  video: ReactNode
  overlay?: ReactNode
  controls: ReactNode
  ratio: number
  live: boolean
  animated: boolean
  fallback: boolean
  comparing: boolean
  ready: boolean
}

export function VideoViewport({
  info, clock, canvasRef, video, overlay, controls, ratio, live, animated, fallback, comparing, ready,
}: ViewportProps) {
  return (
    <section className={`video-panel panel ${live ? 'live-view' : ''}`} aria-label={live ? '动态照片预览' : '视频监看器'}>
      <header className="panel-heading monitor-heading">
        <h2>{live ? <Aperture size={16} /> : <Film size={16} />} {live ? '动态照片预览' : '视频监看器'}</h2>
        <div className="monitor-meta">
          <span className="dimensions">{info.width} × {info.height} {info.fps > 0 && <span>· {Number(info.fps.toFixed(2))} fps</span>}</span>
          <span className={`engine-tag ${fallback ? 'fallback' : ''}`}
            title={fallback ? '播放原片，暂停后由 FFmpeg 生成调色帧' : undefined}>
            <i /> {fallback ? '兼容预览' : '实时 GPU'}
          </span>
        </div>
      </header>
      <div className="stage" style={{ '--media-ratio': ratio } as CSSProperties}>
        <div className="media-plate">
          <div className={`media-stack ${animated ? 'is-animated' : ''}`}>
            {video}
            <canvas ref={canvasRef} className={`video-canvas ${fallback ? 'is-hidden' : ''}`} aria-hidden="true" />
          </div>
          {!ready && <div className="media-loading" role="status">正在载入视频…</div>}
          {overlay}
          {comparing && <span className="before-indicator">原片</span>}
        </div>
      </div>
      <div className="monitor-toolbar">
        {controls}
        {!live && <MediaTime clock={clock} duration={info.duration} />}
      </div>
    </section>
  )
}

export function SplitWipe({ initialPosition, comparing, onChange }: {
  initialPosition: number
  comparing: boolean
  onChange: (position: number) => void
}) {
  const [position, setPosition] = useState(initialPosition)
  const wipe = useRef<HTMLDivElement>(null)
  const drag = useRef<{ pointer: number; origin: number; start: number; width: number } | null>(null)

  function update(value: number) {
    const next = clamp(value, 0, 1)
    setPosition(next)
    onChange(next)
  }

  function move(event: PointerEvent<HTMLDivElement>) {
    const active = drag.current
    if (active?.pointer !== event.pointerId) return
    update(active.start + (event.clientX - active.origin) / active.width)
  }

  function end(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.pointer !== event.pointerId) return
    if (event.type === 'pointerup') move(event)
    drag.current = null
  }

  const percent = Math.round(position * 100)
  return (
    <div className="split-wipe" ref={wipe} data-comparing={comparing || undefined}
      style={{ '--split-x': `${position * 100}%` } as CSSProperties}>
      <span className="split-label split-original">原片</span>
      <span className="split-label split-graded">调色后</span>
      <div className="split-line" aria-hidden="true" />
      <div className="split-handle" role="slider" tabIndex={0} aria-label="分屏对比分割线"
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-valuetext={`${percent}%`}
        onPointerDown={event => {
          if (event.button !== 0 || drag.current || !wipe.current?.clientWidth) return
          event.preventDefault()
          event.currentTarget.focus({ preventScroll: true })
          event.currentTarget.setPointerCapture(event.pointerId)
          drag.current = {
            pointer: event.pointerId, origin: event.clientX, start: position, width: wipe.current.clientWidth,
          }
        }}
        onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end}
        onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
          event.preventDefault()
          event.stopPropagation()
          const step = event.shiftKey ? 0.1 : 0.02
          if (event.key === 'Home') update(0)
          else if (event.key === 'End') update(1)
          else update(position + (event.key === 'ArrowLeft' ? -step : step))
        }}>
        <ChevronsLeftRight size={19} aria-hidden="true" />
      </div>
    </div>
  )
}

function MediaTime({ clock, duration }: { clock: VideoClock; duration: number }) {
  const time = useSyncExternalStore(clock.subscribe, clock.read)
  return <span className="time-readout">{timecode(time)} <span>/ {timecode(duration)}</span></span>
}

export function AudioControl({ muted, volume, hasAudio, exportMuted = false, onMute, onVolume }: {
  muted: boolean
  volume: number
  hasAudio: boolean
  exportMuted?: boolean
  onMute: () => void
  onVolume: (value: number) => void
}) {
  const unavailable = !hasAudio || exportMuted
  const label = !hasAudio ? '视频无音轨' : exportMuted ? '已开启静音导出' : muted || volume === 0 ? '开启声音' : '静音'
  return (
    <div className="audio-control">
      <button className="icon-button" aria-label={label} title={label} aria-pressed={muted || exportMuted} onClick={onMute} disabled={unavailable}>
        {muted || volume === 0 || unavailable ? <VolumeX size={18} /> : <Volume2 size={18} />}
      </button>
      <input type="range" min={0} max={1} step={0.05} value={muted || exportMuted ? 0 : volume} aria-label="音量"
        disabled={unavailable} onChange={event => onVolume(event.currentTarget.valueAsNumber)} />
    </div>
  )
}

export function EditingControls({ playing, ready, looping, comparing, split, onToggle, onLoop, onCompare, onSplit, onCover, audio }: {
  playing: boolean
  ready: boolean
  looping: boolean
  comparing: boolean
  split: boolean
  onToggle: () => void
  onLoop: () => void
  onCompare: (compare: boolean) => void
  onSplit?: () => void
  onCover: () => void
  audio: ReactNode
}) {
  return (
    <>
      <div className="toolbar-group">
        <button className="icon-button play-button" onClick={onToggle} disabled={!ready}
          title={playing ? '暂停 · Space' : '播放 · Space'} aria-label={playing ? '暂停' : '播放'}>
          {playing ? <Pause size={19} fill="currentColor" /> : <Play size={19} fill="currentColor" />}
        </button>
        <button className="icon-button" title="循环选区" aria-label="循环选区" aria-pressed={looping} onClick={onLoop}>
          <Repeat2 size={18} />
        </button>
        {audio}
      </div>
      <div className="toolbar-group monitor-actions">
        <button className="small-button" title="按住对比原片 · B" aria-label="按住对比原片" aria-pressed={comparing}
          onPointerDown={event => {
            if (event.button !== 0) return
            event.currentTarget.setPointerCapture(event.pointerId)
            onCompare(true)
          }}
          onPointerUp={() => onCompare(false)} onPointerCancel={() => onCompare(false)}
          onLostPointerCapture={() => onCompare(false)} onBlur={() => onCompare(false)}
          onKeyDown={event => {
            if (event.key === ' ' || event.key === 'Enter') onCompare(true)
          }}
          onKeyUp={event => {
            if (event.key === ' ' || event.key === 'Enter') onCompare(false)
          }}>
          <Columns2 size={15} /> <span>按住对比原片</span>
        </button>
        {onSplit && <button className="small-button" title="分屏对比 · V" aria-label="分屏对比" aria-pressed={split}
          onClick={onSplit}><Split size={15} /> <span>分屏对比</span></button>}
        <button className="small-button" title="设为封面 · C" aria-label="设为封面" onClick={onCover}>
          <Aperture size={15} /> <span>设为封面</span>
        </button>
      </div>
    </>
  )
}

export function ResetPlaybackButton({ onClick }: { onClick: () => void }) {
  return <button className="button secondary" onClick={onClick}><RotateCcw size={15} /> 返回封面</button>
}
