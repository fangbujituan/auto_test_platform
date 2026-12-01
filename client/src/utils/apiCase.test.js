import { describe, expect, it } from 'vitest'
import { apiCasePayload, apiCaseRequest, apiCaseRequestChanges, rebaseApiCaseAfterSave, findApiResource } from './apiCase'

describe('API case request and response snapshots', () => {
  it.each([false, 0, '', null])('preserves a %s request/response body and copies independent assertions', body => {
    const tab = { editableApi: { method: 'POST', body, headers: { 'X-Test': 'yes' }, assertions: [{ type: 'status_code' }] },
      responseData: { responseSnapshot: { status_code: 200, headers: {}, body } } }
    const payload = apiCasePayload(tab, '  边界用例  ', true)
    expect(payload.name).toBe('边界用例')
    expect(payload.request.body).toBe(body)
    expect(payload.response.body).toBe(body)
    expect(payload.request.assertions).toEqual(tab.editableApi.assertions)
    expect(payload.request.assertions).not.toBe(tab.editableApi.assertions)
    payload.request.headers['X-Test'] = 'changed'
    expect(tab.editableApi.headers['X-Test']).toBe('yes')
  })

  it('allows saving without a response and excludes the snapshot when unchecked', () => {
    const tab = { editableApi: { body: null }, responseData: { body: { example: true }, responseSnapshot: null } }
    expect(apiCasePayload(tab, '空响应', true)).toMatchObject({ save_response: true, response: null })
    tab.responseData.responseSnapshot = { status_code: 200, body: false }
    expect(apiCasePayload(tab, '不保存响应', false)).toMatchObject({ save_response: false, response: null })
    expect(apiCaseRequest().timeout).toBe(30)
  })

  it('distinguishes a folder, API and API case with the same numeric ID', () => {
    const apiCase = { type: 'api_case', raw_id: 1 }
    const api = { type: 'api', raw_id: 1, children: [apiCase] }
    const nodes = [{ type: 'folder', raw_id: 1, children: [api] }]
    expect(findApiResource(nodes, 1)).toBe(api)
    expect(findApiResource(nodes, 1, 'api_case')).toBe(apiCase)
    expect(findApiResource(nodes, 1, 'folder')).toBe(nodes[0])
  })

  it('sends only changed request fields and treats reordered object keys as equal', () => {
    const snapshot = { headers: { first: 'a', second: 'b' }, body: { enabled: true }, params: { page: 1 } }
    const edited = { ...snapshot, headers: { second: 'b', first: 'a' }, body: null }
    expect(apiCaseRequestChanges(edited, snapshot)).toEqual({ body: null })
    expect(apiCaseRequestChanges({ ...snapshot, name: 'renamed' }, snapshot)).toEqual({})
  })

  it('refreshes inherited values while retaining edits made after the submission', () => {
    const submitted = { ...apiCaseRequest(), name: '  新名称  ', description: '', status: 1, body: false }
    const current = { ...submitted, body: 0, params: { page: 2 } }
    const result = { name: '新名称', description: '', status: 1,
      request: { ...apiCaseRequest(submitted), headers: { inherited: 'new' }, body: false } }
    const rebased = rebaseApiCaseAfterSave(current, submitted, result)
    expect(rebased.editable).toMatchObject({ name: '新名称', headers: { inherited: 'new' }, body: 0, params: { page: 2 } })
    expect(rebased.snapshot).toMatchObject({ headers: { inherited: 'new' }, body: false, params: {} })
    expect(apiCaseRequestChanges(rebased.editable, rebased.snapshot)).toEqual({ body: 0, params: { page: 2 } })
  })
})

it('preserves scripts and assertions in request snapshots and change detection', () => {
  const current = { pre_script: { language: 'python', code: 'ctx.log("ready")' },
    post_script: { language: 'python', code: 'assert True' }, assertions: [] }
  const snapshot = apiCaseRequest(current)
  expect(snapshot.pre_script).toEqual(current.pre_script)
  expect(snapshot.pre_script).not.toBe(current.pre_script)
  expect(apiCaseRequestChanges({ ...current, post_script: {} }, current)).toEqual({ post_script: {} })
})
