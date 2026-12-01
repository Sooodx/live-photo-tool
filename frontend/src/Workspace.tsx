import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getWaveform, nearestThumbnail, proxyUrl } from './api'
import type { ColorPayload, SessionInfo, ThumbnailList } from './api'
import { ExportDialog } from './components/ExportDialog'
import { FallbackFrame } from './components/FallbackFrame'
import { GradingPanel } from './components/GradingPanel'
import { LivePhotoControls, LivePhotoPreview } from './components/LivePhotoPreview'
import type { LivePhase } from './components/LivePhotoPreview'
import { Timeline } from './components/Timeline'
import { TopBar } from './components/TopBar'
import { AudioControl, EditingControls, SplitWipe, VideoViewport } from './components/VideoViewport'
import { WorkspaceLayout } from './components/WorkspaceLayout'
import { webglColorMatrix } from './engine/colorMatrix'
import { buildToneCurve } from './engine/toneCurve'
import type { Grade } from './engine/webglLutRenderer'
import { useExactPreview } from './hooks/useExactPreview'
import { useExport } from './hooks/useExport'
import { useHotkeys } from './hooks/useHotkeys'
import { useLuts } from './hooks/useLuts'
import { useVideoRenderer } from './hooks/useVideoRenderer'
import { useVideoScrubber } from './hooks/useVideoScrubber'
import { clamp, cleanExportName, isValidSelection, neutralAdjustments } from './model'
import type { Adjustments, OutputFormat, Selection, WorkspaceMode } from './model'

interface WorkspaceProps {
  info: SessionInfo
  thumbnails: ThumbnailList
  resetting: boolean
  onReset: () => void
  notify: (message: string, isError?: boolean) => void
}

const INITIAL_SELECTION_SECONDS = 3

export function Workspace({ info, thumbnails, resetting, onReset, notify }: WorkspaceProps) {
  const { session_id: id, duration, fps, has_audio: hasAudio } = info
  const firstOut = Math.min(INITIAL_SELECTION_SECONDS, duration)
  const [selection, setSelection] = useState<Selection>({ inPoint: 0, outPoint: firstOut, coverTime: firstOut / 2 })
  const [mode, setMode] = useState<WorkspaceMode>('edit')
  const [adjustments, setAdjustments] = useState(neutralAdjustments)
  const [intensity, setIntensity] = useState(100)
  const [format, setFormat] = useState<OutputFormat>('apple')
  const [name, setName] = useState(() => cleanExportName(info.filename.replace(/\.[^.]*$/, '')))
  const [ratio, setRatio] = useState(info.width / info.height)
  const [looping, setLooping] = useState(false)
  const [comparing, setComparing] = useState(false)
  const [splitEnabled, setSplitEnabled] = useState(false)
  const [muted, setMuted] = useState(false)
  const [muteExport, setMuteExport] = useState(false)
  const [volume, setVolume] = useState(0.85)
  const [phase, setPhase] = useState<LivePhase>('idle')
  const [hasPlayed, setHasPlayed] = useState(false)
  const [playingExact, setPlayingExact] = useState(false)
  const [coverReady, setCoverReady] = useState(false)
  const [exactProgress, setExactProgress] = useState(0)
  const [waveform, setWaveform] = useState<number[]>([])

  const drawFrame = useRef<() => void>(() => undefined)
  const exactVideo = useRef<HTMLVideoElement>(null)
  const coverCanvas = useRef<HTMLCanvasElement>(null)
  const splitPosition = useRef(0.5)
  const livePhase = useRef<LivePhase>('idle')
  const editTime = useRef(0)
  const frameDuration = Math.min(duration, 1 / (fps > 0 ? fps : 30))

  const luts = useLuts(id, notify)
  const exporting = useExport(id, notify)
  const { temperature, tint, saturation, exposure, contrast, highlights, shadows, whites, blacks } = adjustments
  const colorMatrix = useMemo(() => webglColorMatrix({ temperature, tint, saturation }), [temperature, tint, saturation])
  const curve = useMemo(() => buildToneCurve({ highlights, shadows, whites, blacks }), [highlights, shadows, whites, blacks])
  const live = mode === 'live'
  const grade = useMemo<Grade>(() => ({
    lut: luts.active?.lut ?? null,
    intensity: intensity / 100,
    colorMatrix,
    exposure,
    contrast,
    curve,
    bypass: !live && comparing,
    splitX: !live && splitEnabled ? splitPosition.current : null,
  }), [luts.active, intensity, colorMatrix, exposure, contrast, curve, live, comparing, splitEnabled])

  const color = useMemo<ColorPayload>(() => ({
    lut_id: luts.active?.id ?? '',
    lut_intensity: intensity / 100,
    adjustments,
  }), [luts.active, intensity, adjustments])

  const { inPoint, outPoint, coverTime } = selection
  const lutThumbnail = nearestThumbnail(thumbnails.items, coverTime)?.url
  const range = { in_point: inPoint, out_point: outPoint, cover_time: coverTime }
  const validSelection = isValidSelection(selection, duration)
  const exportDisabled = !validSelection || luts.loading || resetting
  const exact = useExactPreview(id, color, range, muteExport, notify)
  const video = useVideoScrubber({
    duration,
    loop: looping && mode === 'edit' ? selection : null,
    onFrame: () => drawFrame.current(),
    onError: message => notify(message, true),
  })
  const { clock, ready, pause, seek, toggle, videoRef } = video
  const showingExact = phase === 'idle' ? exact.enabled : playingExact
  const playable = validSelection && !resetting && (showingExact || (ready && coverReady))
  const renderer = useVideoRenderer(videoRef, grade, splitPosition, !live)
  drawFrame.current = () => renderer.draw(true)
  const { supported, capture, requestDraw } = renderer
  const fallback = supported === false
  const toggleSplit = () => { if (supported) setSplitEnabled(enabled => !enabled) }
  const changeSplit = useCallback((position: number) => {
    if (splitPosition.current === position) return
    splitPosition.current = position
    requestDraw()
  }, [requestDraw])

  useEffect(() => {
    if (videoRef.current) videoRef.current.volume = volume
    if (exactVideo.current) exactVideo.current.volume = volume
  }, [showingExact, mode, videoRef, volume])

  useEffect(() => {
    if (!hasAudio) return
    const controller = new AbortController()
    void getWaveform(id, controller.signal).then(peaks => {
      if (!controller.signal.aborted) setWaveform(peaks)
    })
    return () => controller.abort()
  }, [id, hasAudio])

  useEffect(() => {
    if (mode !== 'live' || !ready || phase !== 'idle') return
    let active = true
    seek(coverTime, () => {
      if (active && livePhase.current === 'idle' && coverCanvas.current && capture(coverCanvas.current)) setCoverReady(true)
    })
    return () => { active = false }
  }, [mode, ready, phase, coverTime, grade, supported, seek, capture])

  const updateSelection = useCallback((next: Selection, time: number) => {
    setSelection(next)
    seek(time)
  }, [seek])

  function markIn() {
    const time = clamp(clock.read(), 0, duration - frameDuration)
    setSelection(previous => {
      const outPoint = Math.min(duration, Math.max(previous.outPoint, time + frameDuration))
      return { inPoint: time, outPoint, coverTime: clamp(previous.coverTime, time, outPoint) }
    })
  }

  function markOut() {
    const time = clamp(clock.read(), frameDuration, duration)
    setSelection(previous => {
      const inPoint = Math.max(0, Math.min(previous.inPoint, time - frameDuration))
      return { inPoint, outPoint: time, coverTime: clamp(previous.coverTime, inPoint, time) }
    })
  }

  function markCover() {
    const time = clock.read()
    setSelection(previous => ({ ...previous, coverTime: clamp(time, previous.inPoint, previous.outPoint) }))
  }

  const adjust = useCallback((changes: Partial<Adjustments>) => {
    setAdjustments(previous => Object.entries(changes).every(([key, value]) => previous[key as keyof Adjustments] === value)
      ? previous : { ...previous, ...changes })
  }, [])

  const resetGrade = useCallback(() => {
    setAdjustments(neutralAdjustments)
    setIntensity(100)
  }, [])

  function stopLive() {
    livePhase.current = 'idle'
    setPhase('idle')
    pause()
    exactVideo.current?.pause()
    setExactProgress(0)
    // A very short hold can start and stop in the same React render.
    seek(coverTime, () => {
      if (livePhase.current === 'idle' && coverCanvas.current && capture(coverCanvas.current)) setCoverReady(true)
    })
  }

  function beginAnimation() {
    if (livePhase.current !== 'starting') return
    livePhase.current = 'playing'
    setPhase('playing')
    setHasPlayed(true)
  }

  function playLive() {
    if (!playable || livePhase.current !== 'idle') return
    const player = showingExact ? exactVideo.current : null
    livePhase.current = 'starting'
    setPlayingExact(Boolean(player))
    setPhase('starting')
    if (player) {
      player.currentTime = 0
      player.volume = volume
      void player.play().catch(error => {
        if (livePhase.current !== 'starting' || error.name === 'AbortError') return
        stopLive()
        notify('无法播放 FFmpeg 校验片段', true)
      })
    } else {
      video.playRange(inPoint, outPoint, beginAnimation, stopLive)
    }
  }

  function changeMode(next: WorkspaceMode) {
    if (mode === next) return
    if (next === 'live') {
      editTime.current = clock.read()
      pause()
      setComparing(false)
      setCoverReady(false)
    } else {
      stopLive()
      seek(editTime.current)
    }
    setMode(next)
  }

  function changeExact(enabled: boolean) {
    if (livePhase.current !== 'idle') stopLive()
    exact.change(enabled)
  }

  useHotkeys(mode === 'edit' ? {
    mode,
    toggle,
    step(direction, halfSecond) {
      pause()
      seek(clock.read() + direction * (halfSecond ? 0.5 : 1 / (fps > 0 ? fps : 30)))
    },
    markIn,
    markOut,
    markCover,
    compare: setComparing,
    toggleSplit,
  } : { mode, play: playLive, stop: () => { if (livePhase.current !== 'idle') stopLive() } })

  const effectiveMuted = muted || (live && muteExport)
  const audio = <AudioControl muted={muted} volume={volume} hasAudio={hasAudio} exportMuted={live && muteExport}
    onMute={() => {
      if (!muted && volume === 0) {
        setVolume(0.85)
      } else {
        setMuted(!muted)
        if (muted && volume === 0) setVolume(0.85)
      }
    }}
    onVolume={next => { setVolume(next); setMuted(false) }} />
  const fallbackFrame = fallback && ready && !comparing && (live ? !showingExact : !video.playing)
    ? <FallbackFrame sessionId={id} clock={clock} lockedTime={live ? coverTime : undefined} color={color} /> : null
  const exactMedia = live && showingExact && exact.clipUrl ? (
    <video ref={exactVideo} className={`exact-video ${phase === 'playing' ? 'is-animated' : ''}`}
      src={exact.clipUrl} playsInline preload="auto" muted={effectiveMuted}
      onLoadedMetadata={event => { event.currentTarget.volume = volume }}
      onPlaying={beginAnimation} onEnded={stopLive}
      onError={() => {
        stopLive()
        exact.change(false)
        notify('无法加载 FFmpeg 校验片段', true)
      }}
      onTimeUpdate={event => {
        const player = event.currentTarget
        if (livePhase.current === 'playing' && player.duration > 0) setExactProgress(player.currentTime / player.duration)
      }} />
  ) : null

  return (
    <>
      <TopBar info={info} mode={mode} onMode={changeMode} onReset={onReset} resetting={resetting}
        actions={<ExportDialog format={format} name={name} width={info.width} height={info.height} duration={outPoint - inPoint}
          hasAudio={hasAudio} muteAudio={muteExport}
          lutName={luts.list.find(lut => lut.id === luts.active?.id)?.name ?? '原片'}
          adjusted={Object.values(adjustments).some(value => value !== 0)} progress={exporting.progress}
          cancelling={exporting.cancelling} error={exporting.error}
          disabled={exportDisabled} onFormat={setFormat} onName={setName} onMuteAudio={setMuteExport} onCancel={exporting.cancel}
          onExport={() => exporting.start({ ...range, ...color, format, output_name: cleanExportName(name), mute_audio: muteExport })} />} />
      <main className="workspace">
        <WorkspaceLayout live={live}
          preview={<VideoViewport info={info} clock={clock} canvasRef={renderer.canvasRef}
            ratio={ratio} live={live} animated={phase === 'playing'} fallback={fallback} comparing={!live && comparing}
            ready={ready || (live && showingExact)}
            video={<video ref={videoRef} className="proxy-video" src={proxyUrl(id)}
              crossOrigin="anonymous" playsInline preload="auto" muted={effectiveMuted}
              onLoadedMetadata={event => {
                const { videoWidth, videoHeight } = event.currentTarget
                if (videoHeight) setRatio(videoWidth / videoHeight)
              }} />}
            overlay={live ? (
              <LivePhotoPreview selection={selection} format={format} clock={clock} phase={phase} hasPlayed={hasPlayed}
                coverRef={coverCanvas} coverReady={coverReady} exactCover={showingExact ? exact.coverUrl : undefined}
                fallbackFrame={fallbackFrame} exactMedia={exactMedia} exactProgress={showingExact ? exactProgress : null}
                playable={playable} onPlay={playLive} onStop={stopLive} />
            ) : supported && splitEnabled && ready ? <SplitWipe initialPosition={splitPosition.current}
              comparing={comparing} onChange={changeSplit} /> : fallbackFrame}
            controls={live ? (
              <LivePhotoControls phase={phase} format={format} onFormat={setFormat}
                exact={showingExact} available={exact.available} busy={exact.busy}
                validationDisabled={exportDisabled || phase !== 'idle'}
                playable={playable} onPlay={playLive} onStop={stopLive}
                onValidate={() => { void exact.validate() }} onExact={changeExact} audio={audio} />
            ) : (
              <EditingControls playing={video.playing} ready={ready} looping={looping} comparing={comparing}
                split={splitEnabled} onSplit={supported ? toggleSplit : undefined}
                onToggle={toggle} onLoop={() => setLooping(!looping)} onCompare={setComparing} onCover={markCover} audio={audio} />
            )} />}
          timeline={<Timeline hidden={live} selection={selection} thumbnails={thumbnails} waveform={waveform}
            hasAudio={hasAudio} muteExport={muteExport} onToggleMuteExport={() => setMuteExport(current => !current)}
            duration={duration} frameDuration={frameDuration} clock={clock} onChange={updateSelection} onScrub={seek} onDragStart={pause} />}
          grading={<GradingPanel luts={luts.list} selectedId={luts.requestedId} intensity={intensity} adjustments={adjustments}
            curve={curve} histogram={renderer.histogram} thumbnail={lutThumbnail} lutLoading={luts.loading} lutUploading={luts.uploading}
            loadCube={luts.loadPreview} onSelect={luts.select} onUpload={luts.upload} onRemove={luts.remove}
            onIntensity={setIntensity} onAdjust={adjust} onReset={resetGrade} />} />
      </main>
    </>
  )
}
