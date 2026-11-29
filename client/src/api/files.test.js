import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError } from 'axios'
import request, { csrfClient, resetCsrfToken } from './request'
import { downloadFile, getFilePolicy, getFiles, restoreFile, trashFile, uploadFile } from './files'
import { compareExcelDB } from './toolbox'
import { createSkillVersion } from './skillEvaluation'
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))
const original = request.defaults.adapter; const originalCsrf = csrfClient.defaults.adapter
const response = (config, data) => ({ data, config, status: 200, statusText: 'OK', headers: {} })
let adapter
beforeEach(() => {
  resetCsrfToken()
  csrfClient.defaults.adapter = config => Promise.resolve(response(config, { code: 0, data: { csrf_token: 'file-test-token' } }))
  adapter = vi.fn(async config => response(config, { code: 0, data: { id: 'file-1' } }))
  request.defaults.adapter = adapter
})
afterEach(() => { request.defaults.adapter = original; csrfClient.defaults.adapter = originalCsrf; resetCsrfToken() })

describe('authenticated unified file transport', () => {
  it('uploads multipart bytes with project, purpose, CSRF, cancellation and progress', async () => {
    const controller = new AbortController(); const progress = vi.fn()
    await uploadFile(new Blob(['archive']), { purpose: 'skill_package', projectId: 7, signal: controller.signal, onUploadProgress: progress })
    const config = adapter.mock.calls[0][0]
    expect(config).toMatchObject({ url: '/files', method: 'post', withCredentials: true, silentError: true, signal: controller.signal, onUploadProgress: progress })
    expect(config.headers.get('X-CSRF-Token')).toBe('file-test-token')
    expect(config.data.get('projectId')).toBe('7')
    expect(config.data.get('purpose')).toBe('skill_package')
    expect(await config.data.get('file').text()).toBe('archive')
  })
  it('omits project scope for personal files and includes explicit scope for project reads', async () => {
    await getFiles(undefined, { status: 'trashed', page: 2, page_size: 30 })
    await getFilePolicy(9)
    expect(adapter.mock.calls[0][0].params).toEqual({ status: 'trashed', page: 2, page_size: 30 })
    expect(adapter.mock.calls[1][0].params).toEqual({ project_id: 9 })
  })
  it('preserves structured authorization failures returned as a download blob', async () => {
    request.defaults.adapter = config => Promise.reject(new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, {}, { status: 403, config, data: new Blob([JSON.stringify({ message: '无权下载此文件', reasonCode: 'FILE_PERMISSION_DENIED' })], { type: 'application/json' }) }))
    await expect(downloadFile('opaque/id')).rejects.toMatchObject({ response: { data: { message: '无权下载此文件', reasonCode: 'FILE_PERMISSION_DENIED' } } })
  })
  it('authenticates soft deletion and restoration without a permanent-delete request', async () => {
    await trashFile('f1'); await restoreFile('f1')
    expect(adapter.mock.calls.map(([config]) => [config.method, config.url, config.headers.get('X-CSRF-Token')])).toEqual([
      ['delete', '/files/f1', 'file-test-token'], ['post', '/files/f1/restore', 'file-test-token'],
    ])
  })
  it('sends file references as JSON to both business APIs and forwards cancellation', async () => {
    const signal = new AbortController().signal
    await createSkillVersion(1, 2, { fileId: 'f1' }, signal)
    await compareExcelDB({ fileId: 'f2', sql: 'select 1', mappings: [], sheet_name: '' }, signal)
    expect(adapter.mock.calls[0][0]).toMatchObject({ data: JSON.stringify({ fileId: 'f1' }), signal })
    expect(adapter.mock.calls[1][0]).toMatchObject({ data: JSON.stringify({ fileId: 'f2', sql: 'select 1', mappings: [], sheet_name: '' }), signal })
    expect(adapter.mock.calls[1][0].headers.get('Content-Type')).toBe('application/json')
  })
  it('does not transport an upload that was already canceled', async () => {
    const controller = new AbortController(); controller.abort()
    await expect(uploadFile(new Blob(['a']), { signal: controller.signal })).rejects.toMatchObject({ code: 'ERR_CANCELED' })
    expect(adapter).not.toHaveBeenCalled()
  })
})
