// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AutomationStepEditor from './AutomationStepEditor.vue'
let app, host
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
beforeEach(() => { vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }); host = document.createElement('div'); document.body.append(host) })
afterEach(() => { app?.unmount(); host?.remove(); document.body.innerHTML = ''; vi.unstubAllGlobals() })
async function mount(props) { app = createApp({ render: () => h(AutomationStepEditor, props) }); app.use(ElementPlus); app.mount(host); await flush() }
const button = text => [...document.querySelectorAll('button')].find(node => node.textContent.trim() === text)
function input(label, value) { const node = document.querySelector(`[aria-label="${label}"]`); node.value = value; node.dispatchEvent(new Event('input', { bubbles: true })) }
it('emits a real standalone wait configuration and blocks duplicate saves while saving', async () => {
  const save = vi.fn(); const props = reactive({ visible: true, kind: 'wait', saving: false, onSave: save })
  await mount(props)
  input('步骤名称', '等待数据同步'); input('等待秒数', '2.5'); await flush(); button('添加步骤').click(); await flush()
  expect(save).toHaveBeenCalledWith({ step_type: 'wait', name: '等待数据同步', config: { seconds: 2.5 } })
  props.saving = true; await flush(); button('添加步骤').click(); expect(save).toHaveBeenCalledOnce()
})
it('does not save invalid JSON and preserves the edited source until corrected', async () => {
  const save = vi.fn(); await mount({ visible: true, kind: 'http', onSave: save })
  input('请求地址', 'https://example.test/api'); input('查询参数 JSON', '{broken'); await flush(); button('添加步骤').click(); await flush()
  expect(save).not.toHaveBeenCalled(); expect(document.body.textContent).toContain('查询参数必须是有效 JSON')
  input('查询参数 JSON', '{"id": 123}'); await flush(); button('添加步骤').click(); await flush()
  expect(save.mock.calls[0][0].config.request.params).toEqual({ id: 123 })
})
it('accepts bare JSON variable values and never saves an invalid Body draft', async () => {
  const save = vi.fn()
  const step = { step_type: 'http', name: '变量请求', config: { request: {
    method: 'POST', url: 'https://example.test/api', body: { old: true }, body_provided: true,
  } } }
  await mount({ visible: true, kind: 'http', step, onSave: save })
  input('请求体', '{"id":{{user_id}},}'); await flush(); button('保存步骤').click(); await flush()
  expect(save).not.toHaveBeenCalled()
  expect(document.body.textContent).toContain('请求体必须是有效 JSON')
  input('请求体', '{"id":{{user_id}},"items":[{{payload}},false]}')
  input('查询参数 JSON', '{"page":{{page}}}')
  input('请求头 JSON', '{"X-Request":{{request_id}}}')
  input('变量提取 JSON', '[{"name":"selected","type":"json_path","expression":"$.missing","required":false,"default":{{fallback}}}]')
  await flush(); button('保存步骤').click(); await flush()
  expect(save.mock.calls[0][0].config.request).toMatchObject({
    params: { page: '{{page}}' }, headers: { 'X-Request': '{{request_id}}' },
    body: { id: '{{user_id}}', items: ['{{payload}}', false] },
    extracts: [{ name: 'selected', type: 'json_path', expression: '$.missing', required: false, default: '{{fallback}}' }],
  })
  expect(step.config.request.body).toEqual({ old: true })
})
it('parses curl into an editable HTTP preview and never saves the command as a shell step', async () => {
  const save = vi.fn(); await mount({ visible: true, kind: 'curl', onSave: save })
  expect(button('添加步骤').disabled).toBe(true)
  input('cURL 命令', "curl 'https://example.test/token?scope=a&scope=b' -H 'Accept: application/json'"); await flush(); button('解析 cURL').click(); await flush()
  expect(document.body.textContent).toContain('请求预览')
  input('请求地址', 'https://example.test/new-token'); await flush(); button('添加步骤').click(); await flush()
  expect(save.mock.calls[0][0].step_type).toBe('http')
  expect(save.mock.calls[0][0].config.request.url).toBe('https://example.test/new-token')
  expect(save.mock.calls[0][0].config.request.headers).toEqual({ Accept: 'application/json' })
  expect(save.mock.calls[0][0].config.request.params).toEqual({})
})
it('exposes setup guidance and refuses database steps without an available connection', async () => {
  const save = vi.fn(); await mount({ visible: true, kind: 'database', databaseConnections: [], onSave: save })
  expect(document.body.textContent).toContain('请先由管理员配置服务器数据库连接')
  input('SQL', 'SELECT 1'); await flush(); button('添加步骤').click(); await flush()
  expect(save).not.toHaveBeenCalled(); expect(document.body.textContent).toContain('请选择一个可用的数据库连接')
})
it.each([
  { step_type: 'if', name: '成功分支', config: { left: '{{status}}', operator: 'eq', right: 200 } },
  { step_type: 'if', name: '空值分支', config: { left: null, operator: 'eq', right: null } },
  { step_type: 'foreach', name: '遍历订单', config: { items: [{ id: 1 }, { id: 2 }], item_variable: 'order', index_variable: 'i' } },
  { step_type: 'for', name: '重试三次', config: { count: 3, index_variable: 'attempt' } },
  { step_type: 'for', name: '动态次数', config: { count: '{{count}}', index_variable: 'attempt' } },
  { step_type: 'for', name: '跳过循环', config: { count: 0, index_variable: 'attempt' } },
  { step_type: 'wait', name: '动态等待', config: { seconds: '{{delay}}' } },
  { step_type: 'script', name: '准备变量', config: { script: { language: 'python', enabled: true, code: 'ctx.variables.set("ready", True)' } } },
  { step_type: 'scenario', name: '公共登录', config: { task_id: 17 } },
  { step_type: 'group', name: '准备数据', config: {} },
  { step_type: 'case', name: '单接口用例', config: {} }
])('round trips the existing $step_type configuration without changing types', async step => {
  const save = vi.fn(); await mount({ visible: true, kind: step.step_type, step, onSave: save })
  button('保存步骤').click(); await flush(); expect(save).toHaveBeenCalledWith(step)
})
