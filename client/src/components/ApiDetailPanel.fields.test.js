// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ApiDetailPanel from './ApiDetailPanel.vue'
import { apiCaseRequest, apiFieldDescriptions } from '../utils/apiCase'

let app, host
beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
const settle = async () => { await nextTick(); await nextTick() }

it.each(['params', 'headers', 'body'])('tracks %s descriptions independently from request values', async group => {
  const editableApi = reactive({ ...apiCaseRequest(), name: '测试说明', body_type: 'form',
    params: { page: 1 }, headers: { Accept: 'application/json' }, body: { name: 'demo' },
    field_descriptions: apiFieldDescriptions({ params: { page: '页码' }, headers: { Accept: '响应格式' }, body: { name: '姓名' } }) })
  const key = Object.keys(editableApi[group])[0]
  const originalValue = structuredClone(JSON.parse(JSON.stringify(editableApi[group])))
  const originalNote = editableApi.field_descriptions[group][key]
  host = document.createElement('div'); document.body.append(host)
  app = createApp({ render: () => h(ApiDetailPanel, { editableApi, responseData: { statusCode: 0 }, apiData: { id: `notes-${group}` } }) })
  app.use(ElementPlus); app.mount(host); await settle()
  host.querySelector(`.request-tabs #tab-${group}`).click(); await settle()
  const input = host.querySelector(`.request-tabs #pane-${group} input[placeholder="参数说明"]`)
  expect(input.value).toBe(originalNote)
  input.value = '修改后的说明'
  input.dispatchEvent(new Event('input', { bubbles: true })); await settle()
  expect(editableApi.field_descriptions[group][key]).toBe('修改后的说明')
  expect(editableApi[group]).toEqual(originalValue)
  input.value = originalNote
  input.dispatchEvent(new Event('input', { bubbles: true })); await settle()
  expect(editableApi.field_descriptions[group][key]).toBe(originalNote)
})
