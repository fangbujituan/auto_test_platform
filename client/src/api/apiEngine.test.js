import { beforeEach, describe, expect, it, vi } from 'vitest'
const request = vi.hoisted(() => vi.fn())
vi.mock('./request', () => ({ default: request }))
import { submitManaged, waitForEngineResult } from './apiEngine'
import { testApi, testApiCase, testApiDraft } from './api'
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

describe('unsaved API draft debug requests', () => {
  const options = { includeRequestSnapshot: true, draftId: 'curl-draft' }
  const storageKey = draftId => `api-engine-submission:1:api-draft:1:${draftId}`
  const completedResponse = body => ({ code: 0, data: {
    success: true, lifecycle: 'finished', response: { status_code: 200, body },
    request_snapshot: { method: 'POST', url: 'https://example.test/orders', body,
      body_bytes: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } },
    request_snapshot_available: true,
  } })

  it.each([
    { managed: false, body: false }, { managed: false, body: null },
    { managed: true, body: false }, { managed: true, body: null },
  ])('debugs a draft with a synchronous snapshot without creating an API (managed: $managed, body: $body)', async ({ managed, body }) => {
    const data = { method: 'POST', base_url: 'https://example.test', path: '/orders',
      body, body_type: 'json', environment_id: 3, execution_version: '2.0' }
    const original = structuredClone(data)
    const result = completedResponse(body)
    request.mockResolvedValueOnce({ data: { host: { enabled: managed } } })
    request.mockImplementationOnce(async config => {
      if (managed) {
        expect(JSON.parse(sessionStorage.getItem(storageKey(options.draftId))))
          .toEqual({ idempotency_key: config.headers['Idempotency-Key'] })
      } else {
        expect(config).not.toHaveProperty('headers')
        expect(sessionStorage.getItem(storageKey(options.draftId))).toBeNull()
      }
      return result
    })

    const response = await testApiDraft(1, data, options)

    expect(response).toBe(result)
    expect(response.data.response.body).toBe(body)
    expect(response.data.request_snapshot.body).toBe(body)
    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls.filter(([config]) => config.method === 'post').map(([config]) => config.url))
      .toEqual(['/projects/1/apis/test'])
    expect(request.mock.calls[1][0]).toMatchObject({
      url: '/projects/1/apis/test', method: 'post', timeout: 330_000,
      data: { method: 'POST', base_url: 'https://example.test', path: '/orders',
        body, body_type: 'json', environment_id: 3, include_request_snapshot: true },
    })
    expect(request.mock.calls[1][0].data).not.toHaveProperty('execution_version')
    expect(data).toEqual(original)
    expect(sessionStorage.getItem(storageKey(options.draftId))).toBeNull()
  })

  it('retains the same draft submission key after a network failure for a deliberate retry', async () => {
    const data = { method: 'POST', base_url: 'https://example.test', path: '/orders', body: false }
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockRejectedValueOnce(new Error('draft connection lost'))
    await expect(testApiDraft(1, data, options)).rejects.toThrow('draft connection lost')
    const key = request.mock.calls[1][0].headers['Idempotency-Key']
    expect(JSON.parse(sessionStorage.getItem(storageKey(options.draftId)))).toEqual({ idempotency_key: key })
    expect(request).toHaveBeenCalledTimes(2)

    const result = completedResponse(false)
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(result)
    expect(await testApiDraft(1, data, options)).toBe(result)
    expect(request.mock.calls[3][0].headers['Idempotency-Key']).toBe(key)
    expect(request.mock.calls.filter(([config]) => config.method === 'post').map(([config]) => config.url))
      .toEqual(['/projects/1/apis/test', '/projects/1/apis/test'])
    expect(sessionStorage.getItem(storageKey(options.draftId))).toBeNull()
  })

  it('isolates pending submissions for separate draft tabs, including the default draft', async () => {
    const keys = []
    for (const draftId of [undefined, 'first-tab', 'second-tab']) {
      request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
      request.mockRejectedValueOnce(new Error('lost response'))
      await expect(testApiDraft(1, { method: 'POST', body: null }, { includeRequestSnapshot: true, draftId }))
        .rejects.toThrow('lost response')
      const key = request.mock.calls.at(-1)[0].headers['Idempotency-Key']
      keys.push(key)
      expect(JSON.parse(sessionStorage.getItem(storageKey(draftId || 'default'))).idempotency_key).toBe(key)
    }
    expect(new Set(keys).size).toBe(3)
    expect(request.mock.calls.filter(([config]) => config.method === 'post').map(([config]) => config.url))
      .toEqual(['/projects/1/apis/test', '/projects/1/apis/test', '/projects/1/apis/test'])
    expect(sessionStorage.getItem('api-engine-submission:1:api:1:first-tab')).toBeNull()
  })
})

describe('opt-in synchronous request snapshots', () => {
  const options = { includeRequestSnapshot: true }
  const storageKey = 'api-engine-submission:1:api:1:140'
  const completedRun = () => ({ code: 0, data: { run_id: 'existing-run', state: 'finished', result: {
    lifecycle: 'finished', gate: 'blocked', verdict: 'unverified', steps: [{ status: 'unverified',
      request: { method: 'GET', url: 'https://example.test/orders', headers: { Authorization: '<redacted>' } },
      response: { status_code: 200, body: false }
    }]
  } } })
  const snapshotResponse = () => ({ code: 0, data: {
    success: true, run_id: 'sync-run', lifecycle: 'finished', response: { status_code: 200, body: false },
    request_snapshot: { method: 'POST', url: 'https://example.test/orders',
      headers: { Authorization: 'Bearer executed-test-token' }, body: false, body_bytes: 'false' },
    request_snapshot_available: true
  } })

  it.each([
    { name: 'managed API', managed: true, isCase: false },
    { name: 'managed case', managed: true, isCase: true },
    { name: 'legacy API', managed: false, isCase: false },
    { name: 'legacy case', managed: false, isCase: true }
  ])('keeps the $name synchronous response intact without querying away its snapshot', async ({ managed, isCase }) => {
    const data = { request: { method: 'POST', headers: { Authorization: 'Bearer draft-test-token' }, body: false },
      environment_id: 3, execution_version: '2.0' }
    const originalData = structuredClone(data)
    const result = snapshotResponse()
    const key = isCase ? 'api-engine-submission:1:api-case:1:140:7' : storageKey
    request.mockResolvedValueOnce({ data: { host: { enabled: managed } } })
    request.mockImplementationOnce(async config => {
      if (managed) {
        expect(JSON.parse(sessionStorage.getItem(key))).toEqual({ idempotency_key: config.headers['Idempotency-Key'] })
      } else {
        expect(config).not.toHaveProperty('headers')
        expect(sessionStorage.getItem(key)).toBeNull()
      }
      return result
    })

    const response = isCase
      ? await testApiCase(1, 140, 7, data, options)
      : await testApi(1, 140, data, options)

    expect(response).toBe(result)
    expect(response.data.request_snapshot.headers.Authorization).toBe('Bearer executed-test-token')
    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls[1][0]).toMatchObject({
      url: isCase ? '/projects/1/apis/140/cases/7/test' : '/projects/1/apis/140/test', method: 'post',
      data: { request: data.request, environment_id: 3, include_request_snapshot: true }, timeout: 330_000
    })
    expect(request.mock.calls[1][0].data).not.toHaveProperty('execution_version')
    expect(request.mock.calls[0][0]).not.toHaveProperty('timeout')
    expect(data).toEqual(originalData)
    expect(sessionStorage.getItem(key)).toBeNull()
  })

  it.each([false, true])('keeps explicit opt-out on the existing path (managed: %s)', async managed => {
    request.mockResolvedValueOnce({ data: { host: { enabled: managed } } })
    request.mockResolvedValueOnce(managed ? { data: { run_id: 'existing-run', state: 'queued' } } : { code: 0, data: {} })
    if (managed) request.mockResolvedValueOnce(completedRun())
    await testApi(1, 140, { method: 'GET' }, { includeRequestSnapshot: false })
    const config = request.mock.calls[1][0]
    expect(config.data).not.toHaveProperty('include_request_snapshot')
    if (managed) {
      expect(config.data.execution_version).toBe('2.0')
      expect(config).not.toHaveProperty('timeout')
    } else {
      expect(config.timeout).toBe(330_000)
    }
  })

  it.each([400, 401, 403, 404, 422, 429])('clears a definitely rejected HTTP %s submission before a corrected retry', async status => {
    const rejection = Object.assign(new Error('submission rejected'), { response: { status } })
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockRejectedValueOnce(rejection)

    await expect(testApi(1, 140, { method: 'POST' }, options)).rejects.toBe(rejection)
    const oldKey = request.mock.calls[1][0].headers['Idempotency-Key']
    expect(sessionStorage.getItem(storageKey)).toBeNull()
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(snapshotResponse())
    await testApi(1, 140, { method: 'POST', path: '/corrected' }, options)
    expect(request.mock.calls[3][0].headers['Idempotency-Key']).not.toBe(oldKey)
  })

  it.each([
    { name: 'network failure', error: new Error('connection lost') },
    { name: 'client timeout', error: Object.assign(new Error('request timed out'), { code: 'ECONNABORTED' }) },
    { name: 'HTTP 503', error: Object.assign(new Error('upstream unavailable'), { response: { status: 503 } }) },
    { name: 'HTTP 409', error: Object.assign(new Error('idempotency conflict'), { response: { status: 409 } }) }
  ])('retains only the idempotency key after $name and does not retry automatically', async ({ error }) => {
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockRejectedValueOnce(error)

    await expect(testApi(1, 140, { headers: { Authorization: 'Bearer draft-test-token' } }, options)).rejects.toBe(error)
    const originalKey = request.mock.calls[1][0].headers['Idempotency-Key']
    expect(JSON.parse(sessionStorage.getItem(storageKey))).toEqual({ idempotency_key: originalKey })
    expect(request).toHaveBeenCalledTimes(2)

    const result = { ...snapshotResponse(), data: { ...snapshotResponse().data,
      request_snapshot: null, request_snapshot_available: false } }
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(result)
    expect(await testApi(1, 140, {}, options)).toBe(result)
    expect(request.mock.calls[3][0].headers['Idempotency-Key']).toBe(originalKey)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('shows an existing terminal run once without resubmitting it, then permits a new deliberate run', async () => {
    sessionStorage.setItem(storageKey, JSON.stringify({ idempotency_key: 'original-key', run_id: 'existing-run' }))
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(completedRun())

    const response = await testApi(1, 140, {}, options)

    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls[1][0]).toEqual({ url: '/api-engine/runs/existing-run/result', method: 'get' })
    expect(response.data).toMatchObject({ run_id: 'existing-run', response: { status_code: 200, body: false },
      request_snapshot: null, request_snapshot_available: false })
    expect(sessionStorage.getItem(storageKey)).toBeNull()

    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(snapshotResponse())
    await testApi(1, 140, {}, options)
    expect(request.mock.calls[3][0].method).toBe('post')
    expect(request.mock.calls[3][0].headers['Idempotency-Key']).not.toBe('original-key')
  })

  it('only polls a previously accepted active run and marks its persisted result as missing a snapshot', async () => {
    sessionStorage.setItem(storageKey, JSON.stringify({ idempotency_key: 'original-key', run_id: 'existing-run' }))
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'existing-run', state: 'running' } })
    request.mockResolvedValueOnce(completedRun())

    const response = await testApi(1, 140, {}, options)

    expect(request).toHaveBeenCalledTimes(3)
    for (const [config] of request.mock.calls) {
      expect(config.method).toBe('get')
      expect(config).not.toHaveProperty('timeout')
    }
    expect(response.data.request_snapshot).toBeNull()
    expect(response.data.request_snapshot_available).toBe(false)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('queries an existing accepted run even if managed execution has since been disabled', async () => {
    sessionStorage.setItem(storageKey, JSON.stringify({ idempotency_key: 'original-key', run_id: 'existing-run' }))
    request.mockResolvedValueOnce({ data: { host: { enabled: false } } })
    request.mockResolvedValueOnce(completedRun())

    const response = await testApi(1, 140, {}, options)

    expect(request).toHaveBeenCalledTimes(2)
    expect(request.mock.calls[1][0]).toEqual({ url: '/api-engine/runs/existing-run/result', method: 'get' })
    expect(response.data.request_snapshot_available).toBe(false)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('preserves an unresolved managed submission instead of replaying it through disabled-host legacy execution', async () => {
    sessionStorage.setItem(storageKey, JSON.stringify({ idempotency_key: 'original-key' }))
    request.mockResolvedValueOnce({ data: { host: { enabled: false } } })

    await expect(testApi(1, 140, {}, options)).rejects.toThrow('存在待确认的执行，请先在执行历史确认结果')

    expect(request).toHaveBeenCalledTimes(1)
    expect(JSON.parse(sessionStorage.getItem(storageKey))).toEqual({ idempotency_key: 'original-key' })
  })

  it.each(['state', 'lifecycle'])('polls an active synchronous response described by %s without submitting twice', async stateField => {
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'existing-run', [stateField]: 'running' } })
    request.mockImplementationOnce(async () => {
      const saved = JSON.parse(sessionStorage.getItem(storageKey))
      expect(saved).toEqual({ idempotency_key: request.mock.calls[1][0].headers['Idempotency-Key'], run_id: 'existing-run' })
      return completedRun()
    })

    const response = await testApi(1, 140, {}, options)

    expect(request.mock.calls.filter(([config]) => config.method === 'post')).toHaveLength(1)
    expect(response.data).toMatchObject({ request_snapshot: null, request_snapshot_available: false })
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it.each([true, false])('retains the synchronous POST snapshot after waiting for finish confirmation only when available=%s', async available => {
    const accepted = snapshotResponse()
    Object.assign(accepted.data, { run_id: 'existing-run', state: 'running', lifecycle: 'running',
      request_snapshot_available: available })
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(accepted)
    request.mockImplementationOnce(async () => {
      expect(JSON.parse(sessionStorage.getItem(storageKey))).toEqual({
        idempotency_key: request.mock.calls[1][0].headers['Idempotency-Key'], run_id: 'existing-run'
      })
      return completedRun()
    })

    const response = await testApi(1, 140, {}, options)

    expect(response.data.request_snapshot).toBe(available ? accepted.data.request_snapshot : null)
    expect(response.data.request_snapshot_available).toBe(available)
    expect(response.data.response).toEqual({ status_code: 200, body: false })
    expect(request).toHaveBeenCalledTimes(3)
    expect(request.mock.calls.filter(([config]) => config.method === 'post')).toHaveLength(1)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('retains an accepted run when polling is rejected and resumes with a query on the next click', async () => {
    const denied = Object.assign(new Error('result not found'), { response: { status: 404 } })
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce({ data: { run_id: 'existing-run', state: 'running' } })
    request.mockRejectedValueOnce(denied)

    await expect(testApi(1, 140, {}, options)).rejects.toBe(denied)
    expect(JSON.parse(sessionStorage.getItem(storageKey)).run_id).toBe('existing-run')
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(completedRun())
    await testApi(1, 140, {}, options)

    expect(request.mock.calls.filter(([config]) => config.method === 'post')).toHaveLength(1)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })

  it('clears a synchronous not-executed result without polling', async () => {
    const result = { code: 0, data: { execution_status: 'not_executed', success: false,
      request_snapshot: null, request_snapshot_available: false } }
    request.mockResolvedValueOnce({ data: { host: { enabled: true } } })
    request.mockResolvedValueOnce(result)
    expect(await testApi(1, 140, {}, options)).toBe(result)
    expect(request).toHaveBeenCalledTimes(2)
    expect(sessionStorage.getItem(storageKey)).toBeNull()
  })
})
