import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError } from 'axios'
import { ElMessage } from 'element-plus'
import request from './request'
import { downloadEvaluationArtifact, getEvaluation, getEvaluations } from './evaluation'

vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))

const originalAdapter = request.defaults.adapter
function respond(data, config) {
  return { data, config, status: 200, statusText: 'OK', headers: {} }
}
function fail(config, data, status = 503) {
  return new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, {}, {
    data, config, status, statusText: 'Unavailable', headers: {}
  })
}

beforeEach(() => {
  vi.stubGlobal('localStorage', {
    getItem: key => ({ token: 'test-token', username: 'test-user' })[key] || null
  })
  vi.clearAllMocks()
})

afterEach(() => {
  request.defaults.adapter = originalAdapter
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('evaluation API integration', () => {
  it('uses authenticated, project-independent server pagination', async () => {
    const adapter = vi.fn(async config => respond({ code: 0, data: [], total: 0, page: 2, pageSize: 20 }, config))
    request.defaults.adapter = adapter
    const result = await getEvaluations({ type: 'agent', keyword: 'version', page: 2, page_size: 20 })
    const config = adapter.mock.calls[0][0]
    expect(config.url).toBe('/evaluations')
    expect(config.params).toEqual({ type: 'agent', keyword: 'version', page: 2, page_size: 20 })
    expect(config.withCredentials).toBe(true)
    expect(config.headers.get('Authorization')).toBeUndefined()
    expect(config.headers.get('X-Username')).toBeUndefined()
    expect(result.pageSize).toBe(20)
  })

  it('does not turn an aborted route request into an error notification', async () => {
    request.defaults.adapter = vi.fn()
    const controller = new AbortController()
    controller.abort()
    await expect(getEvaluation(1, controller.signal)).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    expect(request.defaults.adapter).not.toHaveBeenCalled()
    expect(ElMessage.error).not.toHaveBeenCalled()
  })

  it('leaves evaluation errors to the page while preserving existing API notifications', async () => {
    request.defaults.adapter = config => Promise.reject(fail(config, { message: '服务暂不可用' }))
    await expect(getEvaluation(1)).rejects.toMatchObject({ response: { status: 503 } })
    expect(ElMessage.error).not.toHaveBeenCalled()
    await expect(request.get('/projects')).rejects.toMatchObject({ response: { status: 503 } })
    expect(ElMessage.error).toHaveBeenCalledOnce()
    expect(ElMessage.error).toHaveBeenCalledWith('服务暂不可用')
  })

  it('downloads an artifact with authentication before offering a local blob URL', async () => {
    vi.useFakeTimers()
    const artifactBlob = new Blob(['report'], { type: 'application/octet-stream' })
    const adapter = vi.fn(async config => respond(artifactBlob, config))
    request.defaults.adapter = adapter
    const link = { href: '', download: '', click: vi.fn(), remove: vi.fn() }
    vi.stubGlobal('document', { createElement: () => link, body: { appendChild: vi.fn() } })
    vi.stubGlobal('window', { setTimeout })
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:download-test')
    const revoke = vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {})

    await downloadEvaluationArtifact(7, { name: '报告.json', path: 'results/报告.json' })

    const config = adapter.mock.calls[0][0]
    expect(config.url).toBe('/evaluations/7/artifacts/results/%E6%8A%A5%E5%91%8A.json')
    expect(config.responseType).toBe('blob')
    expect(config.withCredentials).toBe(true)
    expect(config.headers.get('Authorization')).toBeUndefined()
    expect(link.download).toBe('报告.json')
    expect(link.href).toBe('blob:download-test')
    expect(link.click).toHaveBeenCalledOnce()
    expect(link.remove).toHaveBeenCalledOnce()
    vi.advanceTimersByTime(1000)
    expect(revoke).toHaveBeenCalledWith('blob:download-test')
  })

  it('preserves the backend explanation when an artifact request returns JSON as a blob', async () => {
    request.defaults.adapter = config => Promise.reject(fail(config,
      new Blob([JSON.stringify({ code: 404, message: '产物不存在' })], { type: 'application/json' }), 404))
    await expect(downloadEvaluationArtifact(7, { name: 'missing.json', path: 'missing.json' }))
      .rejects.toMatchObject({ response: { status: 404, data: { message: '产物不存在' } } })
  })
})
