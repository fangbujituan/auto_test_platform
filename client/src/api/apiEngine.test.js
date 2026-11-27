import { beforeEach, describe, expect, it, vi } from 'vitest'
const request = vi.hoisted(() => vi.fn())
vi.mock('./request', () => ({ default: request }))
import { submitManaged, waitForEngineResult } from './apiEngine'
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
