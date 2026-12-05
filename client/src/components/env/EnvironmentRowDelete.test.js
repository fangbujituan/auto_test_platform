// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EnvironmentRowDelete from './EnvironmentRowDelete.vue'

let app, host

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date('2026-01-01T00:00:00Z'))
})

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  vi.useRealTimers()
})

async function mount(props = {}) {
  const state = reactive(props)
  const confirm = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(EnvironmentRowDelete, { ...state, onConfirm: confirm }) })
  app.mount(host)
  await nextTick()
  return { button: host.querySelector('button'), state, confirm }
}

async function click(button) {
  button.click()
  await nextTick()
}

it('arms on the first click and confirms only a second click within four seconds', async () => {
  const { button, confirm } = await mount({ label: '删除变量' })
  expect(button.type).toBe('button')
  expect(button.getAttribute('aria-label')).toBe('删除变量')
  expect(button.getAttribute('aria-pressed')).toBe('false')
  expect(button.classList.contains('is-armed')).toBe(false)
  const initialPath = button.querySelector('path').getAttribute('d')

  await click(button)
  expect(confirm).not.toHaveBeenCalled()
  expect(button.getAttribute('aria-label')).toBe('确认删除变量')
  expect(button.getAttribute('aria-pressed')).toBe('true')
  expect(button.classList.contains('is-armed')).toBe(true)
  expect(button.querySelector('path').getAttribute('d')).not.toBe(initialPath)
  await vi.advanceTimersByTimeAsync(3999)
  await click(button)
  expect(confirm).toHaveBeenCalledTimes(1)
  expect(button.getAttribute('aria-pressed')).toBe('false')
  expect(button.querySelector('path').getAttribute('d')).toBe(initialPath)
  expect(vi.getTimerCount()).toBe(0)
})

it('returns to minus at four seconds and requires another pair of clicks', async () => {
  const { button, confirm } = await mount()
  await click(button)
  await vi.advanceTimersByTimeAsync(4000)
  await nextTick()
  expect(button.getAttribute('aria-label')).toBe('删除')
  expect(button.getAttribute('aria-pressed')).toBe('false')
  expect(confirm).not.toHaveBeenCalled()
  await click(button)
  expect(confirm).not.toHaveBeenCalled()
  expect(button.getAttribute('aria-pressed')).toBe('true')
  await click(button)
  expect(confirm).toHaveBeenCalledTimes(1)
})

it('does not confirm an expired click when the timeout callback has been delayed', async () => {
  const { button, confirm } = await mount()
  await click(button)
  // Advance wall time without executing callbacks, as can happen in a background tab.
  vi.setSystemTime(Date.now() + 5000)
  expect(button.getAttribute('aria-pressed')).toBe('true')
  await click(button)
  expect(confirm).not.toHaveBeenCalled()
  expect(button.getAttribute('aria-pressed')).toBe('true')
  await vi.advanceTimersByTimeAsync(3999)
  await click(button)
  expect(confirm).toHaveBeenCalledTimes(1)
})

it('clears an armed deletion when disabled and starts fresh after enabling', async () => {
  const { button, state, confirm } = await mount({ disabled: false })
  await click(button)
  state.disabled = true
  await nextTick()
  expect(button.disabled).toBe(true)
  expect(button.getAttribute('aria-pressed')).toBe('false')
  expect(vi.getTimerCount()).toBe(0)
  await click(button)
  expect(confirm).not.toHaveBeenCalled()
  state.disabled = false
  await nextTick()
  await click(button)
  expect(confirm).not.toHaveBeenCalled()
  expect(button.getAttribute('aria-pressed')).toBe('true')
})

it('clears the pending timeout when the row is unmounted', async () => {
  const { button, confirm } = await mount()
  await click(button)
  expect(vi.getTimerCount()).toBe(1)
  app.unmount()
  app = null
  expect(vi.getTimerCount()).toBe(0)
  await vi.advanceTimersByTimeAsync(4000)
  expect(confirm).not.toHaveBeenCalled()
})
