import { beforeEach, expect, it, vi } from 'vitest'
vi.mock('./request', () => ({ default: vi.fn() }))
vi.mock('./apiEngine', () => ({ getEngineCapabilities: vi.fn(), getEngineRun: vi.fn(), submitManaged: vi.fn() }))
import { executeAutomation } from './automation'
import request from './request'
import { getEngineCapabilities, getEngineRun, submitManaged } from './apiEngine'
beforeEach(() => vi.resetAllMocks())
it('uses the independently enabled automation host', async () => {
  getEngineCapabilities.mockResolvedValue({ data: { host: { enabled: false, automation_enabled: true } } })
  submitManaged.mockResolvedValue({ data: { run_id: 'run-1' } })
  expect((await executeAutomation(7, { environment_id: 2 })).data.run_id).toBe('run-1')
  expect(submitManaged).toHaveBeenCalledWith('/automations/7/execute', { environment_id: 2 }, 'automation:7')
  expect(request).not.toHaveBeenCalled()
})
it('restores the actual run when another tab or schedule already submitted', async () => {
  getEngineCapabilities.mockResolvedValue({ data: { host: { automation_enabled: true } } })
  submitManaged.mockRejectedValue({ response: { data: { error: { code: 'task_already_running', details: { run_id: 'cron-run' } } } } })
  getEngineRun.mockResolvedValue({ data: { run_id: 'cron-run', task_id: 7, state: 'running' } })
  expect((await executeAutomation(7)).data.state).toBe('running')
  expect(getEngineRun).toHaveBeenCalledWith('cron-run')
})
