// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ApiAssertionsEditor from './ApiAssertionsEditor.vue'
import { apiCaseRequest } from '../utils/apiCase'
let app, host
beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
async function mount(assertions = []) {
  const state = reactive({ assertions })
  host = document.createElement('div'); document.body.append(host)
  app = createApp({ render: () => h(ApiAssertionsEditor, { modelValue: state.assertions,
    'onUpdate:modelValue': value => { state.assertions = value }, onValidity: value => { state._executionConfigValid = value } }) })
  app.use(ElementPlus); app.mount(host); await nextTick(); return state
}
const click = async text => { [...host.querySelectorAll('button')].find(b => b.textContent.includes(text)).click(); await nextTick() }
it('adds, copies independently, disables and deletes persisted rules', async () => {
  const state = await mount(); await click('新增断言')
  expect(state.assertions[0]).toMatchObject({ type: 'status_code', enabled: true, config: { expected: 200 } })
  await click('复制'); expect(state.assertions).toHaveLength(2)
  expect(state.assertions[0].config).not.toBe(state.assertions[1].config)
  host.querySelector('.el-switch').click(); await nextTick()
  expect(state.assertions[0].enabled).toBe(false)
  await click('删除'); expect(state.assertions).toHaveLength(1)
})
it('blocks malformed typed JSON instead of silently sending the old value', async () => {
  const state = await mount([{ type: 'json_path', name: 'code', config: { path: '$.code', op: 'equals', value: 0 } }])
  const input = host.querySelector('input[placeholder="期望值，支持 {{变量名}}"]')
  input.value = '{'; input.dispatchEvent(new Event('input', { bubbles: true })); await nextTick()
  expect(host.textContent).toContain('请输入有效 JSON')
  expect(() => apiCaseRequest(state)).toThrow('JSON')
  input.value = 'false'; input.dispatchEvent(new Event('input', { bubbles: true })); await nextTick()
  expect(apiCaseRequest(state).assertions[0].config.value).toBe(false)
})
