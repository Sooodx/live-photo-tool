import { useEffect, useRef, useState } from 'react'
import { cancelExport, downloadExport, startExport, waitForExport } from '../api'
import type { ExportPayload } from '../api'
import { exportFilename } from '../model'

export interface ExportProgress {
  stage: 'video' | 'cover' | 'package' | 'ready'
  percent: number
}

interface Operation {
  controller: AbortController
  started: ReturnType<typeof startExport>
  cancellation?: Promise<boolean>
  downloading: boolean
}

export function useExport(sessionId: string, notify: (message: string) => void) {
  const [progress, setProgress] = useState<ExportProgress | null>(null)
  const [cancelling, setCancelling] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const request = useRef<Operation | null>(null)

  useEffect(() => () => {
    const active = request.current
    active?.controller.abort()
    if (active && !active.cancellation && !active.downloading) {
      void active.started.then(({ export_id }) => cancelExport(sessionId, export_id)).catch(() => undefined)
    }
  }, [sessionId])

  async function start(payload: ExportPayload) {
    if (request.current) return false
    const controller = new AbortController()
    const { signal } = controller
    const operation: Operation = { controller, started: startExport(sessionId, payload, signal), downloading: false }
    request.current = operation
    setError(null)
    setProgress({ stage: 'video', percent: 0 })

    try {
      const { export_id } = await operation.started
      const result = await waitForExport(sessionId, export_id, status => {
        const { stage, progress: percent } = status
        if (stage === 'video' || stage === 'cover' || stage === 'package') setProgress({ stage, percent })
      }, signal).catch(error => {
        if (!signal.aborted && !operation.cancellation) void cancelExport(sessionId, export_id).catch(() => undefined)
        throw error
      })

      if (result.status === 'error') throw new Error(result.error || '导出失败')
      if (result.status !== 'ready' || (await operation.cancellation) || signal.aborted) return false

      operation.downloading = true
      setProgress({ stage: 'ready', percent: 100 })
      const blob = await downloadExport(sessionId, export_id, signal)
      if (signal.aborted) return false
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = result.filename ?? exportFilename(payload.output_name, payload.format)
      document.body.append(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      notify('导出完成，下载已开始')
      return true
    } catch (error) {
      if (!signal.aborted) setError(error instanceof Error ? error.message : '导出失败')
      return false
    } finally {
      if (request.current === operation) request.current = null
      setProgress(null)
      setCancelling(false)
    }
  }

  function cancel() {
    const active = request.current
    if (!active || active.cancellation || active.downloading) return
    setCancelling(true)
    setError(null)
    active.cancellation = active.started.then(async ({ export_id }) => {
      try {
        const { cancelled } = await cancelExport(sessionId, export_id)
        if (cancelled) active.controller.abort()
        return cancelled
      } catch (error) {
        if (request.current === active) setError(error instanceof Error ? error.message : '无法取消导出')
        return false
      }
    }, () => false).finally(() => {
      if (request.current !== active) return
      active.cancellation = undefined
      setCancelling(false)
    })
  }

  return { progress, cancelling, error, start, cancel }
}
