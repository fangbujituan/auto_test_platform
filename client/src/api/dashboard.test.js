import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError } from 'axios'
import { ElMessage } from 'element-plus'
import request from './request'
import { getDashboardOverview } from './dashboard'

vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))
const originalAdapter = request.defaults.adapter

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('localStorage', { getItem: key => ({ token: 'test-token', username: 'test-user' })[key] || null })
})
afterEach(() => {
  request.defaults.adapter = originalAdapter
  vi.unstubAllGlobals()
})

describe('dashboard API', () => {
  it('uses the shared authenticated client with one filter set and a cancellation signal', async () => {
    const adapter = vi.fn(async config => ({ data: { code: 0, data: { stats: {} } }, config, status: 200, statusText: 'OK', headers: {} }))
    request.defaults.adapter = adapter
    const controller = new AbortController()
    const result = await getDashboardOverview({ project_id: 4, days: 7 }, controller.signal)
    const config = adapter.mock.calls[0][0]
    expect(config.url).toBe('/dashboard/overview')
    expect(config.baseURL).toBe('/api')
    expect(config.params).toEqual({ project_id: 4, days: 7 })
    expect(config.signal).toBe(controller.signal)
    expect(config.withCredentials).toBe(true)
    expect(config.headers.get('Authorization')).toBeUndefined()
    expect(config.headers.get('X-Username')).toBeUndefined()
    expect(result).toEqual({ code: 0, data: { stats: {} } })
  })

  it('leaves service failures to the page while preserving their status and explanation', async () => {
    request.defaults.adapter = config => Promise.reject(new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, {}, {
      data: { code: 1, message: '无权访问该项目' }, config, status: 403, statusText: 'Forbidden', headers: {},
    }))
    await expect(getDashboardOverview({ project_id: 99 })).rejects.toMatchObject({ response: { status: 403, data: { message: '无权访问该项目' } } })
    expect(ElMessage.error).not.toHaveBeenCalled()
  })

  it('does not send an already cancelled request or emit a toast', async () => {
    request.defaults.adapter = vi.fn()
    const controller = new AbortController()
    controller.abort()
    await expect(getDashboardOverview({}, controller.signal)).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    expect(request.defaults.adapter).not.toHaveBeenCalled()
    expect(ElMessage.error).not.toHaveBeenCalled()
  })
})
