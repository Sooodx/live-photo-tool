import { useEffect, useRef } from 'react'

interface EditHotkeys {
  mode: 'edit'
  toggle: () => void
  step: (direction: number, halfSecond: boolean) => void
  markIn: () => void
  markOut: () => void
  markCover: () => void
  compare: (down: boolean) => void
  toggleSplit: () => void
}

interface LiveHotkeys {
  mode: 'live'
  play: () => void
  stop: () => void
}

type Hotkeys = EditHotkeys | LiveHotkeys

export function useHotkeys(hotkeys: Hotkeys) {
  const current = useRef(hotkeys)
  current.current = hotkeys
  const mode = hotkeys.mode

  useEffect(() => {
    let comparing = false
    let holdingSpace = false

    const stopHolding = () => {
      if (!holdingSpace) return
      holdingSpace = false
      const keys = current.current
      if (keys.mode === 'live') keys.stop()
    }
    const stopComparing = () => {
      if (!comparing) return
      comparing = false
      const keys = current.current
      if (keys.mode === 'edit') keys.compare(false)
    }

    const keydown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return
      const target = event.target instanceof Element ? event.target : null
      const keys = current.current
      if (keys.mode === 'live' && event.code === 'Escape') {
        holdingSpace = false
        keys.stop()
        return
      }

      if (target?.closest('input, select, textarea, [contenteditable]:not([contenteditable="false"])')) return
      if (event.code === 'Space') {
        // The preview surface uses the same hold behavior when focused.
        if (target?.closest('button, a[href], [role="button"], [role="slider"]') &&
            !(keys.mode === 'live' && target.closest('[data-live-surface]'))) return
        event.preventDefault()
        if (event.repeat) return
        if (keys.mode === 'live') {
          holdingSpace = true
          keys.play()
        } else {
          keys.toggle()
        }
        return
      }

      if (keys.mode !== 'edit') return
      switch (event.code) {
        case 'ArrowLeft':
        case 'ArrowRight':
          keys.step(event.code === 'ArrowLeft' ? -1 : 1, event.shiftKey)
          break
        case 'KeyI':
          keys.markIn()
          break
        case 'KeyO':
          keys.markOut()
          break
        case 'KeyC':
          keys.markCover()
          break
        case 'KeyB':
          if (!event.repeat) {
            comparing = true
            keys.compare(true)
          }
          break
        case 'KeyV':
          if (!event.repeat) keys.toggleSplit()
          break
        default:
          return
      }
      event.preventDefault()
    }
    const keyup = (event: KeyboardEvent) => {
      if (event.code === 'KeyB') stopComparing()
      if (event.code === 'Space' && holdingSpace) {
        event.preventDefault()
        stopHolding()
      }
    }
    const blur = () => {
      stopComparing()
      stopHolding()
    }

    window.addEventListener('keydown', keydown)
    window.addEventListener('keyup', keyup)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', keydown)
      window.removeEventListener('keyup', keyup)
      window.removeEventListener('blur', blur)
    }
  }, [mode])
}
