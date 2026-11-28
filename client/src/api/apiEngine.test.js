import { beforeEach, describe, expect, it, vi } from 'vitest'
const request = vi.hoisted(() => vi.fn())
vi.mock('./request', () => ({ default: request }))
import { submitManaged, waitForEngineResult } from './apiEngine'
import { testApi, testApiCase } from './api'
import { authState } from '../stores/auth'

function memoryStorage() {
  const entries = new Map()
  return { getItem: key => entries.get(key) ?? null, setItem: (key, value) => entries.set(key, value), removeItem: key => entries.delete(key) }
}

beforeEach(() => {
  request.mockReset()
  vi.useRealTimers()
  vi.stubGlobal('sessionStorage', memoryStorage())
  authState.user = { id: 1, username: 'alice' }
})

describe('API engine submissions and queries', () => {
  it('executes a saved API case through its own route and submission scope', async () => {
    const data = { request: { method: 'POST', body: false }, environment_id: 3 }
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'case-run', state: 'queued' } })
    request.mockResolvedValueOnce({ data: { run_id: 'case-run', state: 'finished', result: {
      gate: 'blocked', verdict: 'unverified', steps: [{ status: 'unverified', response: { status_code: 200, body: null } }]
    } } })
    const response = await testApiCase(1, 7, 7, data)
    expect(request.mock.calls[1][0]).toMatchObject({ url: '/projects/1/apis/7/cases/7/test',
      data: { ...data, execution_version: '2.0' } })
    expect(response.data.response.body).toBeNull()
    expect(sessionStorage.getItem('api-engine-submission:1:api-case:1:7:7')).toBeNull()
    expect(sessionStorage.getItem('api-engine-submission:1:api:1:7')).toBeNull()
  })

  it('returns a missing-target debug result without polling or retaining a pending submission', async () => {
    const notExecuted = { code: 0, data: {
      execution_status: 'not_executed', success: false, passed: false, gate: 'blocked',
      error: { type: 'configuration_error', message: '未发送：请填写基础 URL' }
    } }
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(notExecuted)

    const result = await testApi(1, 140, { method: 'GET', base_url: '', path: '/api/sprints' })

    expect(result).toEqual(notExecuted)
    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls[1][0].url).toBe('/projects/1/apis/140/test')
    expect(sessionStorage.getItem('api-engine-submission:1:api:1:140')).toBeNull()

    // A corrected request starts a new submission and displays its actual result.
    const previousKey = request.mock.calls[1][0].headers['Idempotency-Key']
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'configured-run', state: 'queued' } })
    request.mockResolvedValueOnce({ data: { run_id: 'configured-run', state: 'finished', result: {
      gate: 'blocked', verdict: 'unverified', steps: [{ status: 'unverified', response: { status_code: 200 } }]
    } } })
    const executed = await testApi(1, 140, { method: 'GET', base_url: 'https://example.test', path: '/api/sprints' })
    expect(request.mock.calls[3][0].headers['Idempotency-Key']).not.toBe(previousKey)
    expect(request.mock.calls[4][0].url).toBe('/api-engine/runs/configured-run/result')
    expect(executed.data.response.status_code).toBe(200)
    expect(executed.data.passed).toBe(false)
  })

  it('preserves the not-executed result through the legacy debug path', async () => {
    const result = { code: 0, data: { execution_status: 'not_executed', success: false } }
    request.mockResolvedValueOnce({ data: { host: { enabled: false } } })
    request.mockResolvedValueOnce(result)
    expect(await testApi(1, 140, { base_url: '', path: '/api/sprints' })).toEqual(result)
    expect(request).toHaveBeenCalledTimes(2)
  })

  it.each([undefined, 120])('gives only the synchronous legacy test a bounded run wait (request timeout: %s)', async timeout => {
    const data = { method: 'GET', base_url: 'https://example.test', path: '/api/sprints' }
    if (timeout !== undefined) data.timeout = timeout
    const result = { code: 0, data: { response: { status_code: 200 } } }
    request.mockResolvedValueOnce({ data: { host: { enabled: false } } })
    request.mockResolvedValueOnce(result)

    expect(await testApi(1, 140, data)).toBe(result)
    expect(request.mock.calls[0][0]).not.toHaveProperty('timeout')
    expect(request.mock.calls[1][0]).toEqual({
      url: '/projects/1/apis/140/test', method: 'post', data, timeout: 330_000
    })
    expect(request).toHaveBeenCalledTimes(2)
  })

  it('keeps managed submissions and individual result queries on the short request timeout', async () => {
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'managed-run', state: 'queued' } })
    request.mockResolvedValueOnce({ data: { run_id: 'managed-run', state: 'finished', result: {
      gate: 'blocked', verdict: 'unverified', steps: [{ status: 'unverified', response: { status_code: 200 } }]
    } } })

    const response = await testApi(1, 140, { method: 'GET', base_url: 'https://example.test', path: '/api/sprints' })

    expect(response.data.response.status_code).toBe(200)
    expect(request).toHaveBeenCalledTimes(3)
    expect(request.mock.calls[1][0].data.execution_version).toBe('2.0')
    expect(request.mock.calls[2][0].url).toBe('/api-engine/runs/managed-run/result')
    for (const [config] of request.mock.calls) expect(config).not.toHaveProperty('timeout')
  })

  it.each([false, true])('does not automatically replay a timed-out test submission (managed: %s)', async enabled => {
    vi.useFakeTimers()
    const timeoutError = Object.assign(new Error('test request timed out'), { code: 'ECONNABORTED' })
    request.mockResolvedValueOnce({ data: { host: { enabled } } })
    request.mockRejectedValueOnce(timeoutError)

    await expect(testApi(1, 140, { method: 'POST', base_url: 'https://example.test', path: '/api/sprints' }))
      .rejects.toBe(timeoutError)
    await vi.advanceTimersByTimeAsync(330_000)

    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls.filter(([config]) => config.method === 'post')).toHaveLength(1)
    expect(vi.getTimerCount()).toBe(0)
    vi.useRealTimers()
  })

  it('reuses the original key after a lost response rather than starting another logical run', async () => {
    request.mockRejectedValueOnce(new Error('connection lost'))
    await expect(submitManaged('/execute', {}, 'task:1')).rejects.toThrow('connection lost')
    const original = request.mock.calls[0][0].headers['Idempotency-Key']
    request.mockResolvedValueOnce({ code: 0, data: { run_id: 'r', state: 'queued' } })
    await submitManaged('/execute', {}, 'task:1')
    expect(request.mock.calls[1][0].headers['Idempotency-Key']).toBe(original)
    request.mockResolvedValueOnce({ code: 0, data: { run_id: 'r', state: 'running' } })
    await submitManaged('/execute', {}, 'task:1')
    expect(request.mock.calls[2][0].method).toBe('get')
  })

  it('polls accepted work, then stops at the actual terminal state', async () => {
    vi.useFakeTimers()
    request.mockResolvedValueOnce({ data: { run_id: 'r', state: 'cancelling' } })
    request.mockResolvedValueOnce({ data: { run_id: 'r', state: 'cancelled', gate: 'blocked' } })
    const result = waitForEngineResult('r')
    await vi.advanceTimersByTimeAsync(700)
    expect((await result).data.state).toBe('cancelled')
    await vi.advanceTimersByTimeAsync(5000)
    expect(request).toHaveBeenCalledTimes(2)
    expect(vi.getTimerCount()).toBe(0)
    vi.useRealTimers()
  })

  it('aborts polling when the consumer leaves without implying cancellation of execution', async () => {
    vi.useFakeTimers()
    request.mockResolvedValue({ data: { run_id: 'r', state: 'running' } })
    const controller = new AbortController()
    const result = waitForEngineResult('r', { signal: controller.signal })
    await vi.advanceTimersByTimeAsync(1)
    controller.abort()
    expect(await result).toBeNull()
    expect(vi.getTimerCount()).toBe(0)
    expect(request).toHaveBeenCalledTimes(1)
    vi.useRealTimers()
  })
})
