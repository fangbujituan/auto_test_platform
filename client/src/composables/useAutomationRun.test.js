// @vitest-environment jsdom
import { createApp, h } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useAutomationRun } from './useAutomationRun'
import { getActiveAutomationRuns, cancelAutomation } from '../api/automation'
import { waitForEngineResult, submissionFor } from '../api/apiEngine'
vi.mock('../api/automation', () => ({ getActiveAutomationRuns: vi.fn(), cancelAutomation: vi.fn() }))
vi.mock('../api/apiEngine', () => ({ waitForEngineResult: vi.fn(), submissionFor: vi.fn() }))
let app, element, tracker
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r }); return { promise, resolve } }
beforeEach(() => {
  vi.resetAllMocks()
  submissionFor.mockReturnValue({ clear: vi.fn() })
  element = document.createElement('div')
  app = createApp({ setup() { tracker = useAutomationRun(); return () => h('div') } })
  app.mount(element)
})
afterEach(() => app.unmount())
it('discards a late active-run discovery after switching tasks', async () => {
  const old = deferred()
  getActiveAutomationRuns.mockReturnValueOnce(old.promise).mockResolvedValueOnce({ data: [] })
  const first = tracker.restore(1, 10)
  await tracker.restore(1, 11)
  old.resolve({ data: [{ run_id: 'old', task_id: 10 }] }); await first
  expect(tracker.activeRun.value).toBeNull()
  expect(waitForEngineResult).not.toHaveBeenCalled()
})
it('ignores poll callbacks and completion from a previous task', async () => {
  tracker.reset(10)
  const pending = deferred()
  let update
  waitForEngineResult.mockImplementation((id, options) => { update = options.onUpdate; return pending.promise })
  const watching = tracker.watchRun('old', 10)
  tracker.reset(11)
  update({ run_id: 'old' })
  pending.resolve({ data: { run_id: 'old', state: 'finished' } }); await watching
  expect(tracker.activeRun.value).toBeNull()
  expect(submissionFor).not.toHaveBeenCalled()
})
it('recovers server-triggered runs without browser submission state', async () => {
  getActiveAutomationRuns.mockResolvedValue({ data: [{ run_id: 'cron', task_id: 10 }] })
  waitForEngineResult.mockResolvedValue({ data: { run_id: 'cron', task_id: 10, state: 'finished' } })
  await tracker.restore(1, 10)
  await Promise.resolve()
  expect(tracker.activeRun.value.state).toBe('finished')
  expect(submissionFor('automation:10').clear).toHaveBeenCalled()
})
it('cancels the requested task/run even when a history row belongs to another task', async () => {
  tracker.reset(11)
  cancelAutomation.mockResolvedValue({ data: { run_id: 'old', task_id: 10 } })
  await tracker.cancel({ run_id: 'old', task_id: 10 })
  expect(cancelAutomation).toHaveBeenCalledWith(10, 'old')
  expect(tracker.activeRun.value).toBeNull()
})
