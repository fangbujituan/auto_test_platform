import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, nextTick } from 'vue'
import { getDashboardOverview } from '../api/dashboard'
import { useDashboard } from './useDashboard'

vi.mock('../api/dashboard', () => ({ getDashboardOverview: vi.fn() }))

// A DOM-free renderer runs the actual Vue lifecycle and automatically stops
// component watchers on unmount, without adding a browser-emulation dependency.
const renderer = createRenderer({
  createElement: () => ({}), createText: () => ({}), createComment: () => ({}),
  insert: () => {}, remove: () => {}, patchProp: () => {},
  setText: () => {}, setElementText: () => {},
  parentNode: () => null, nextSibling: () => null,
})

function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => { resolve = res; reject = rej })
  return { promise, resolve, reject }
}
function response(id = 'first') {
  return { code: 0, data: { id, projects: [{ id: 1, name: '项目 A' }], updated_at: '2026-11-05T02:00:00Z' } }
}
async function settle() {
  await Promise.resolve()
  await nextTick()
  await Promise.resolve()
}

let app, state, listeners, documentStub
function mount() {
  app = renderer.createApp({ setup() { state = useDashboard(); return () => null } })
  app.mount({})
  return state
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  listeners = new Map()
  documentStub = {
    hidden: false,
    addEventListener: vi.fn((name, fn) => listeners.set(name, fn)),
    removeEventListener: vi.fn((name, fn) => {
      if (listeners.get(name) === fn) listeners.delete(name)
    }),
  }
  vi.stubGlobal('document', documentStub)
  vi.stubGlobal('window', { setInterval, clearInterval })
})

afterEach(() => {
  app?.unmount()
  app = undefined
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('dashboard snapshot lifecycle', () => {
  it('loads one consistent snapshot with the default date range', async () => {
    getDashboardOverview.mockResolvedValueOnce(response())
    mount()
    expect(getDashboardOverview).toHaveBeenCalledWith({ days: 30 }, expect.any(AbortSignal))
    expect(state.loading.value).toBe(true)
    await settle()
    expect(state.snapshot.value.id).toBe('first')
    expect(state.projects.value).toEqual([{ id: 1, name: '项目 A' }])
    expect(state.updatedAt.value).toBe('2026-11-05T02:00:00Z')
    expect(state.loading.value).toBe(false)
    expect(state.error.value).toBe('')
  })

  it('ignores superseded responses even when the transport ignores cancellation', async () => {
    const first = deferred(), second = deferred()
    getDashboardOverview.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    mount()
    const oldSignal = getDashboardOverview.mock.calls[0][1]
    state.days.value = 7
    state.projectId.value = 12
    await nextTick()
    expect(oldSignal.aborted).toBe(true)
    expect(getDashboardOverview).toHaveBeenCalledTimes(2)
    expect(getDashboardOverview.mock.calls[1][0]).toEqual({ days: 7, project_id: 12 })
    first.resolve(response('old'))
    await settle()
    expect(state.snapshot.value).toBeNull()
    expect(state.loading.value).toBe(true)
    second.resolve(response('current'))
    await settle()
    expect(state.snapshot.value.id).toBe('current')
    expect(state.loading.value).toBe(false)
  })

  it('preserves a successful snapshot and its timestamp after a refresh failure', async () => {
    getDashboardOverview.mockResolvedValueOnce(response())
    mount()
    await settle()
    const original = state.snapshot.value
    getDashboardOverview.mockRejectedValueOnce({ message: 'Request failed', response: { data: { message: '指标服务暂不可用' } } })
    await state.refresh()
    expect(state.snapshot.value).toBe(original)
    expect(state.updatedAt.value).toBe(original.updated_at)
    expect(state.error.value).toBe('指标服务暂不可用')
    expect(state.stale.value).toBe(true)
    expect(state.loading.value).toBe(false)
  })

  it('clears the previous scope immediately and does not mislabel it as current data on failure', async () => {
    getDashboardOverview.mockResolvedValueOnce(response())
    mount()
    await settle()
    const selected = deferred()
    getDashboardOverview.mockReturnValueOnce(selected.promise)
    state.projectId.value = 1
    await nextTick()
    expect(state.snapshot.value).toBeNull()
    expect(state.updatedAt.value).toBeNull()
    expect(state.projects.value).toEqual([{ id: 1, name: '项目 A' }])
    selected.reject(new Error('当前项目加载失败'))
    await settle()
    expect(state.snapshot.value).toBeNull()
    expect(state.stale.value).toBe(false)
    expect(state.error.value).toBe('当前项目加载失败')
  })

  it('keeps failures from an old request from replacing the current error state', async () => {
    const first = deferred(), second = deferred()
    getDashboardOverview.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    mount()
    state.days.value = 90
    await nextTick()
    first.reject(new Error('旧请求失败'))
    await settle()
    expect(state.error.value).toBe('')
    expect(state.loading.value).toBe(true)
    second.resolve(response('latest'))
    await settle()
    expect(state.snapshot.value.id).toBe('latest')
    expect(state.stale.value).toBe(false)
  })

  it('rejects an invalid server envelope without replacing a valid snapshot', async () => {
    getDashboardOverview.mockResolvedValueOnce(response())
    mount()
    await settle()
    getDashboardOverview.mockResolvedValueOnce({ code: 0, data: null })
    await state.refresh()
    expect(state.error.value).toBe('指标数据不可用')
    expect(state.snapshot.value.id).toBe('first')
    expect(state.stale.value).toBe(true)
  })

  it('pauses automatic refresh while hidden or disabled and avoids overlapping polls', async () => {
    getDashboardOverview.mockResolvedValueOnce(response())
    mount()
    await settle()
    documentStub.hidden = true
    vi.advanceTimersByTime(60_000)
    expect(getDashboardOverview).toHaveBeenCalledTimes(1)
    documentStub.hidden = false
    state.autoRefresh.value = false
    vi.advanceTimersByTime(60_000)
    listeners.get('visibilitychange')()
    expect(getDashboardOverview).toHaveBeenCalledTimes(1)
    state.autoRefresh.value = true
    const ongoing = deferred()
    getDashboardOverview.mockReturnValueOnce(ongoing.promise)
    listeners.get('visibilitychange')()
    expect(getDashboardOverview).toHaveBeenCalledTimes(2)
    vi.advanceTimersByTime(120_000)
    expect(getDashboardOverview).toHaveBeenCalledTimes(2)
    ongoing.resolve(response('refreshed'))
    await settle()
    expect(state.snapshot.value.id).toBe('refreshed')
  })

  it('aborts an in-flight request and stops timers and listeners on unmount', async () => {
    const pending = deferred()
    getDashboardOverview.mockReturnValueOnce(pending.promise)
    mount()
    const signal = getDashboardOverview.mock.calls[0][1]
    app.unmount()
    app = undefined
    expect(signal.aborted).toBe(true)
    expect(listeners.has('visibilitychange')).toBe(false)
    vi.advanceTimersByTime(120_000)
    expect(getDashboardOverview).toHaveBeenCalledTimes(1)
    pending.resolve(response('too-late'))
    await settle()
    expect(state.snapshot.value).toBeNull()
    expect(state.updatedAt.value).toBeNull()
  })
})
