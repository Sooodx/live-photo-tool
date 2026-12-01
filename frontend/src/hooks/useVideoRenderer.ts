import { useCallback, useEffect, useRef, useState } from 'react'
import { WebGLLutRenderer } from '../engine/webglLutRenderer'
import type { Grade } from '../engine/webglLutRenderer'
import type { RefObject } from 'react'

function createHistogram() {
  let bins: Uint8Array | null = null
  const listeners = new Set<() => void>()
  return {
    read: () => bins,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    publish(next: Uint8Array | null) {
      if (next === bins || (next && bins && next.every((value, index) => value === bins?.[index]))) return
      bins = next
      for (const listener of listeners) listener()
    },
  }
}

export type VideoHistogram = Pick<ReturnType<typeof createHistogram>, 'read' | 'subscribe'>

export function useVideoRenderer(videoRef: RefObject<HTMLVideoElement | null>, grade: Grade,
  splitPosition: RefObject<number>, showHistogram: boolean) {
  const [supported, setSupported] = useState<boolean | null>(null)
  const [histogram] = useState(createHistogram)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const renderer = useRef<WebGLLutRenderer | null>(null)
  const gradeRef = useRef(grade)
  gradeRef.current = grade
  const sampleEnabled = useRef(showHistogram)
  sampleEnabled.current = showHistogram
  const lastSample = useRef(-Infinity)
  const drawRaf = useRef<number | undefined>(undefined)

  const draw = useCallback((uploadFrame: boolean) => {
    const video = videoRef.current
    const engine = renderer.current
    const current = gradeRef.current
    if (!video || !engine?.render(video, current, uploadFrame, undefined,
      current.splitX === null ? null : splitPosition.current)) return
    const now = performance.now()
    if (sampleEnabled.current && (video.paused || now - lastSample.current >= 100)) {
      lastSample.current = now
      histogram.publish(engine.sampleHistogram())
    }
  }, [histogram, splitPosition, videoRef])

  const capture = useCallback((snapshot: HTMLCanvasElement) => {
    const video = videoRef.current
    if (!video || video.seeking || video.readyState < video.HAVE_CURRENT_DATA) return false
    if (renderer.current?.render(video, gradeRef.current, true, snapshot)) return true
    snapshot.width = video.videoWidth
    snapshot.height = video.videoHeight
    snapshot.getContext('2d')?.drawImage(video, 0, 0)
    return true
  }, [videoRef])

  const requestDraw = useCallback(() => {
    if (drawRaf.current !== undefined) return
    drawRaf.current = requestAnimationFrame(() => {
      drawRaf.current = undefined
      draw(false)
    })
  }, [draw])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    renderer.current = new WebGLLutRenderer(canvas, available => {
      setSupported(available)
      if (available) {
        requestAnimationFrame(() => draw(true))
      } else {
        histogram.publish(null)
      }
    })

    const resize = new ResizeObserver(requestDraw)
    resize.observe(canvas)
    const video = videoRef.current
    video?.addEventListener('pause', requestDraw)
    window.addEventListener('resize', requestDraw)
    return () => {
      resize.disconnect()
      video?.removeEventListener('pause', requestDraw)
      window.removeEventListener('resize', requestDraw)
      if (drawRaf.current !== undefined) cancelAnimationFrame(drawRaf.current)
      drawRaf.current = undefined
      renderer.current?.destroy()
      renderer.current = null
    }
  }, [draw, histogram, requestDraw, videoRef])

  useEffect(requestDraw, [grade, showHistogram, requestDraw])

  return { canvasRef, capture, draw, supported, requestDraw, histogram }
}
