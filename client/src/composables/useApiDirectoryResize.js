import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const MIN_WIDTH = 240
const DEFAULT_WIDTH = 350
const STORAGE_KEY = 'atp:api-directory-width'

export function useApiDirectoryResize(workspaceRef) {
  const preferredWidth = ref(DEFAULT_WIDTH)
  const maxWidth = ref(DEFAULT_WIDTH)
  const resizing = ref(false)
  const width = computed(() => Math.min(maxWidth.value, Math.max(MIN_WIDTH, preferredWidth.value)))
  let observer
  let drag

  const measure = () => {
    if (workspaceRef.value) {
      maxWidth.value = Math.max(MIN_WIDTH, Math.floor(workspaceRef.value.getBoundingClientRect().width / 2))
    }
  }

  const remember = () => {
    try { localStorage.setItem(STORAGE_KEY, String(preferredWidth.value)) } catch { /* Storage is optional. */ }
  }

  const stop = () => {
    if (!drag) return
    const previous = drag
    drag = null
    resizing.value = false
    document.body.style.cursor = previous.cursor
    document.body.style.userSelect = previous.userSelect
    if (previous.target.hasPointerCapture(previous.pointerId)) {
      previous.target.releasePointerCapture(previous.pointerId)
    }
    remember()
  }

  const start = event => {
    if (event.button !== 0 || !event.isPrimary || drag) return
    event.preventDefault()
    measure()
    event.currentTarget.focus()
    event.currentTarget.setPointerCapture(event.pointerId)
    drag = {
      target: event.currentTarget, pointerId: event.pointerId,
      startX: event.clientX, startWidth: width.value,
      cursor: document.body.style.cursor, userSelect: document.body.style.userSelect,
    }
    resizing.value = true
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }

  const move = event => {
    if (!drag || event.pointerId !== drag.pointerId) return
    preferredWidth.value = Math.min(maxWidth.value, Math.max(MIN_WIDTH,
      drag.startWidth + event.clientX - drag.startX))
  }

  const reset = () => {
    preferredWidth.value = DEFAULT_WIDTH
    remember()
  }

  const keydown = event => {
    const step = event.shiftKey ? 50 : 10
    const next = { ArrowLeft: width.value - step, ArrowRight: width.value + step,
      Home: MIN_WIDTH, End: maxWidth.value }[event.key]
    if (next === undefined) return
    event.preventDefault()
    preferredWidth.value = Math.min(maxWidth.value, Math.max(MIN_WIDTH, next))
    remember()
  }

  onMounted(() => {
    try {
      const stored = Number(localStorage.getItem(STORAGE_KEY))
      if (Number.isFinite(stored) && stored >= MIN_WIDTH) preferredWidth.value = stored
    } catch { /* Keep the default when storage is unavailable. */ }
    measure()
    observer = new ResizeObserver(measure)
    observer.observe(workspaceRef.value)
    window.addEventListener('blur', stop)
  })

  onBeforeUnmount(() => {
    stop()
    observer?.disconnect()
    window.removeEventListener('blur', stop)
  })

  return { width, minWidth: MIN_WIDTH, maxWidth, resizing, start, move, stop, reset, keydown }
}
