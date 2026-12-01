import { useId, useRef } from 'react'
import { Apple, Download, LoaderCircle, Smartphone, Volume2, VolumeX, X } from 'lucide-react'
import type { ExportProgress } from '../hooks/useExport'
import { exportFilename, exportVideoDimensions } from '../model'
import type { OutputFormat } from '../model'

const options = [
  { value: 'apple', icon: Apple, label: 'Apple Live Photo', detail: 'HEIC + MOV · ZIP 压缩包' },
  { value: 'samsung', icon: Smartphone, label: '安卓 / 三星 Motion Photo', detail: '内嵌视频的 JPG · 请以原文件传输' },
] as const

const stageLabels = {
  video: '正在编码调色视频…',
  cover: '正在生成高画质封面…',
  package: '正在封装动态照片元数据…',
  ready: '正在触发下载…',
} as const

export function ExportDialog({ format, name, width, height, duration, hasAudio, muteAudio, lutName, adjusted, progress, cancelling, error,
  disabled, onFormat, onName, onMuteAudio, onExport, onCancel }: {
  format: OutputFormat
  name: string
  width: number
  height: number
  duration: number
  hasAudio: boolean
  muteAudio: boolean
  lutName: string
  adjusted: boolean
  progress: ExportProgress | null
  cancelling: boolean
  error: string | null
  disabled: boolean
  onFormat: (format: OutputFormat) => void
  onName: (name: string) => void
  onMuteAudio: (muted: boolean) => void
  onExport: () => Promise<boolean>
  onCancel: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const filename = exportFilename(name, format)
  const [videoWidth, videoHeight] = exportVideoDimensions(width, height, format)
  const videoSize = `${videoWidth} × ${videoHeight}`
  const resolution = format === 'apple' ? videoSize : `封面 ${width} × ${height} · 视频 ${videoSize}`
  const stage = progress ? cancelling ? '正在取消导出…' : stageLabels[progress.stage] : ''

  return (
    <>
      <button className="button primary topbar-export" type="button" aria-haspopup="dialog"
        disabled={disabled || Boolean(progress)} onClick={() => dialog.current?.showModal()}>
        {progress ? <LoaderCircle className="spin" size={16} /> : <Download size={16} />}
        {progress ? '导出中…' : '导出'}
      </button>
      <dialog className="export-dialog" ref={dialog} aria-labelledby={titleId}
        onKeyDown={event => event.stopPropagation()}
        onCancel={event => { if (progress) event.preventDefault() }}>
        <form className="export-form" onSubmit={event => {
          event.preventDefault()
          if (disabled || progress) return
          void onExport().then(success => { if (success) dialog.current?.close() })
        }}>
          <header className="export-dialog-heading">
            <h2 id={titleId}>导出动态照片</h2>
            {!progress && <button className="icon-button" type="button" aria-label="关闭导出"
              onClick={() => dialog.current?.close()}><X size={17} /></button>}
          </header>
          {progress ? (
            <div className="export-progress">
              <div className="export-stage" role="status"><LoaderCircle className="spin" size={16} /> {stage}</div>
              <div className="export-progress-track">
                <progress value={progress.percent} max={100} aria-label="导出进度" />
                <span>{progress.percent}%</span>
              </div>
              {error && <p className="export-error" role="alert">{error}</p>}
              <button className="button secondary export-confirm" type="button" autoFocus
                disabled={cancelling || progress.stage === 'ready'} onClick={onCancel}>取消导出</button>
            </div>
          ) : <>
            <fieldset className="export-options">
              <legend>导出格式</legend>
              {options.map(({ value, icon: Icon, label, detail }) => (
                <label className="export-option" key={value}>
                  <Icon size={19} aria-hidden="true" />
                  <span className="export-option-text">
                    <span>{label}</span>
                    <span className="export-option-detail">{detail}</span>
                  </span>
                  <input type="radio" name="format" value={value} checked={format === value}
                    onChange={() => onFormat(value)} />
                </label>
              ))}
            </fieldset>
            <label className={`export-option ${!hasAudio ? 'is-disabled' : ''}`}>
              {!hasAudio || muteAudio ? <VolumeX size={19} aria-hidden="true" /> : <Volume2 size={19} aria-hidden="true" />}
              <span className="export-option-text">
                <span>静音导出</span>
                <span className="export-option-detail">
                  {hasAudio ? '移除原声音轨，仅保留画面' : '原视频不含音轨'}
                </span>
              </span>
              <input type="checkbox" checked={hasAudio && muteAudio} disabled={!hasAudio}
                onChange={event => onMuteAudio(event.currentTarget.checked)} />
            </label>
            <label className="filename-field">
              <span>文件名</span>
              <input type="text" value={name} onChange={event => onName(event.currentTarget.value)}
                maxLength={120} placeholder="IMG_0001" />
            </label>
            <dl className="export-summary" aria-label="输出规格">
              <div><dt>输出文件</dt>
                <dd><strong>{filename}</strong>{format === 'apple' && ' (HEIC + MOV)'}</dd></div>
              <div><dt>画面与时长</dt><dd>{resolution} · {duration.toFixed(2)}s</dd></div>
              <div><dt>音频</dt><dd>{!hasAudio ? '无音轨' : muteAudio ? '静音导出（已移除音轨）' : '保留原声音轨 (AAC)'}</dd></div>
              <div><dt>色彩配置</dt><dd>{lutName} · {adjusted ? '已应用色彩或色调调整' : '无额外调整'}</dd></div>
            </dl>
            {error && <p className="export-error" role="alert">{error}</p>}
            <button className="button primary export-confirm" type="submit" disabled={disabled}>
              <Download size={16} /> 开始导出
            </button>
          </>}
        </form>
      </dialog>
    </>
  )
}
