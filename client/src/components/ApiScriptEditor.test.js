// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { EditorView } from '@codemirror/view'
import { undo } from '@codemirror/commands'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ApiScriptEditor from './ApiScriptEditor.vue'
import { getScriptDatabaseConnections } from '../api/api'

vi.mock('../api/api', () => ({ getScriptDatabaseConnections: vi.fn() }))

let app, host
const settle = async () => { await nextTick(); await Promise.resolve(); await nextTick() }
beforeEach(() => {
  vi.clearAllMocks()
  getScriptDatabaseConnections.mockReset()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})
afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('[id^="el-popper-container-"]').forEach(node => node.remove())
  vi.unstubAllGlobals()
})

async function mount(options = {}) {
  const state = reactive({
    phase: 'pre', projectId: null, databaseConnections: null,
    value: { code: 'ctx.log("existing")', language: 'python', enabled: true }, ...options,
  })
  host = document.createElement('div'); document.body.append(host)
  app = createApp({ render: () => h(ApiScriptEditor, { phase: state.phase, modelValue: state.value,
    projectId: state.projectId, databaseConnections: state.databaseConnections,
    'onUpdate:modelValue': value => { state.value = value } }) })
  app.use(ElementPlus); app.mount(host); await settle()
  const editor = EditorView.findFromDOM(host.querySelector('.cm-content'))
  return { state, editor }
}

async function chooseTemplate(title) {
  if (host.querySelector('.template-back')) await returnToTemplates()
  const button = [...host.querySelectorAll('.template-item')].find(item => item.querySelector('strong').textContent === title)
  expect(button).toBeDefined()
  button.click()
  await settle()
}

async function returnToTemplates() {
  host.querySelector('.template-back').click()
  await settle()
}

async function inputValue(selector, value) {
  const input = host.querySelector(selector)
  expect(input).not.toBeNull()
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.dispatchEvent(new Event('change', { bubbles: true }))
  await settle()
}

const insertButton = () => host.querySelector('.template-insert')
const preview = () => host.querySelector('[aria-label="模板代码预览"]').textContent
function deferred() {
  let resolve, reject
  const promise = new Promise((success, failure) => { resolve = success; reject = failure })
  return { promise, resolve, reject }
}

it('updates the script immediately and appends examples without replacing existing code', async () => {
  const { state, editor } = await mount()
  editor.dispatch({ changes: { from: editor.state.doc.length, insert: '\nctx.log("latest")' } })
  expect(state.value.code).toContain('latest')
  ;[...host.querySelectorAll('button')].find(button => button.textContent.includes('插入示例')).click()
  await nextTick()
  expect(state.value.code).toContain('existing')
  expect(state.value.code).toContain('ctx.utils.uuid()')
  expect(editor.state.doc.toString()).toBe(state.value.code)
  host.querySelector('.el-switch').click(); await nextTick()
  expect(state.value.enabled).toBe(false)
  expect(state.value.code).toContain('latest')
})

it('appends templates to the latest code as an undoable edit and preserves a disabled script', async () => {
  const { state, editor } = await mount({ value: { code: 'ctx.log("existing")', enabled: false, language: 'python' } })
  await chooseTemplate('等待时间')
  const latest = '\nctx.log("latest")'
  editor.dispatch({ changes: { from: editor.state.doc.length, insert: latest }, userEvent: 'input.type' })
  const beforeInsert = editor.state.doc.toString()
  // Selecting existing text must not cause the template to replace it.
  editor.dispatch({ selection: { anchor: 0, head: 8 } })
  insertButton().click()
  await settle()
  expect(state.value.code).toBe(`${beforeInsert}\n\n# 等待 500 毫秒\nctx.wait(500)\n`)
  expect(state.value.enabled).toBe(false)
  expect(editor.state.doc.toString()).toBe(state.value.code)
  expect(undo(editor)).toBe(true)
  await settle()
  expect(state.value.code).toBe(beforeInsert)
  expect(state.value.enabled).toBe(false)
})

it('filters templates, returns with the search and existing script intact, and recovers from an empty search', async () => {
  const { state } = await mount()
  expect(host.querySelectorAll('.template-item')).toHaveLength(8)
  expect(insertButton()).toBeNull()
  await inputValue('input[aria-label="搜索脚本模板"]', '请求头')
  expect(host.querySelectorAll('.template-item')).toHaveLength(1)
  await chooseTemplate('设置请求头')
  expect(host.querySelector('.template-list')).toBeNull()
  expect(host.querySelector('input[aria-label="搜索脚本模板"]')).toBeNull()
  expect(preview()).toContain('ctx.request.headers["Authorization"]')
  expect(state.value.code).toBe('ctx.log("existing")')
  await returnToTemplates()
  expect(host.querySelector('input[aria-label="搜索脚本模板"]').value).toBe('请求头')
  expect(host.querySelectorAll('.template-item')).toHaveLength(1)
  expect(state.value.code).toBe('ctx.log("existing")')
  await chooseTemplate('设置请求头')
  insertButton().click()
  await settle()
  expect(state.value.code).toContain('ctx.request.headers["Authorization"]')
  const afterInsert = state.value.code
  await returnToTemplates()
  expect(host.querySelector('input[aria-label="搜索脚本模板"]').value).toBe('请求头')
  expect(state.value.code).toBe(afterInsert)
  await inputValue('input[aria-label="搜索脚本模板"]', '不存在的模板')
  expect(host.querySelector('.template-empty').textContent).toContain('没有匹配的模板')
  expect(insertButton()).toBeNull()
  await inputValue('input[aria-label="搜索脚本模板"]', '')
  expect(host.querySelectorAll('.template-item')).toHaveLength(8)
  await chooseTemplate('设置变量')
  expect(preview()).toContain('ctx.variables.set("user_id", user_id)')
  expect(state.value.code).toBe(afterInsert)
})

it('inserts the configured wait in milliseconds and refuses an empty duration', async () => {
  const { state } = await mount({ value: {} })
  await chooseTemplate('等待时间')
  await inputValue('.el-input-number input', '750')
  expect(preview()).toContain('ctx.wait(750)')
  insertButton().click()
  await settle()
  expect(state.value.code).toBe('# 等待 750 毫秒\nctx.wait(750)\n')
  await inputValue('.el-input-number input', '')
  expect(insertButton().disabled).toBe(true)
  insertButton().click()
  await settle()
  expect(state.value.code).toBe('# 等待 750 毫秒\nctx.wait(750)\n')
  await inputValue('.el-input-number input', '0')
  expect(insertButton().disabled).toBe(false)
  expect(preview()).toContain('ctx.wait(0)')
})

it('does not fetch connections until selected and disables insertion for an empty connection list', async () => {
  getScriptDatabaseConnections.mockResolvedValue({ code: 0, data: [] })
  await mount({ projectId: 7 })
  expect(getScriptDatabaseConnections).not.toHaveBeenCalled()
  await chooseTemplate('连接数据库')
  expect(getScriptDatabaseConnections).toHaveBeenCalledExactlyOnceWith(7)
  expect(insertButton().disabled).toBe(true)
  expect(host.textContent).toContain('暂无可用连接')
  await chooseTemplate('等待时间')
  await chooseTemplate('连接数据库')
  expect(getScriptDatabaseConnections).toHaveBeenCalledTimes(1)
})

it('previews and inserts a selected project connection without fetching supplied connections', async () => {
  const { state } = await mount({ projectId: 7, databaseConnections: [
    { id: 'disabled', name: '不可用连接', enabled: false },
    { id: 'reports', name: '报表库' },
    { id: 'orders', name: '订单库' },
  ] })
  await chooseTemplate('连接数据库')
  expect(getScriptDatabaseConnections).not.toHaveBeenCalled()
  expect(preview()).toContain('ctx.db.query("reports",')
  expect(insertButton().disabled).toBe(false)
  host.querySelector('.el-select__wrapper').click()
  await settle()
  const options = [...document.querySelectorAll('.el-select-dropdown__item')]
  expect(options.map(option => option.textContent)).not.toContain('不可用连接')
  options.find(option => option.textContent === '订单库').click()
  await settle()
  expect(preview()).toContain('ctx.db.query("orders",')
  insertButton().click()
  await settle()
  expect(state.value.code).toContain('ctx.db.query("orders", "SELECT :value AS value", {"value": 1})')
  expect(state.value.code).toContain('ctx.variables.set("query_result", result["rows"])')
})

it('shows a failed connection request separately from an empty list and can retry', async () => {
  getScriptDatabaseConnections.mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce({ code: 0, data: [{ id: 'reports', name: '报表库' }] })
  await mount({ projectId: 7 })
  await chooseTemplate('连接数据库')
  expect(host.querySelector('[role="alert"]').textContent).toContain('加载失败')
  expect(host.textContent).not.toContain('暂无可用连接')
  expect(insertButton().disabled).toBe(true)
  host.querySelector('.template-error button').click()
  await settle()
  expect(getScriptDatabaseConnections).toHaveBeenCalledTimes(2)
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(insertButton().disabled).toBe(false)
  expect(preview()).toContain('ctx.db.query("reports",')
})

it('ignores an old project response and inserts only the current project connection', async () => {
  const first = deferred(), second = deferred()
  getScriptDatabaseConnections.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
  const { state } = await mount({ projectId: 7 })
  await chooseTemplate('连接数据库')
  expect(insertButton().disabled).toBe(true)
  state.projectId = 8
  await settle()
  expect(getScriptDatabaseConnections.mock.calls).toEqual([[7], [8]])
  second.resolve({ code: 0, data: [{ id: 'project-eight', name: '项目八数据库' }] })
  await settle()
  expect(preview()).toContain('ctx.db.query("project-eight",')
  first.resolve({ code: 0, data: [{ id: 'project-seven', name: '项目七数据库' }] })
  await settle()
  expect(preview()).toContain('ctx.db.query("project-eight",')
  expect(preview()).not.toContain('project-seven')
  expect(insertButton().disabled).toBe(false)
  insertButton().click()
  await settle()
  expect(state.value.code).toContain('ctx.db.query("project-eight",')
  expect(state.value.code).not.toContain('project-seven')
})

it('preserves the post-script example workflow without the pre-script template panel', async () => {
  const { state } = await mount({ phase: 'post', projectId: 7 })
  expect(host.querySelector('.script-templates')).toBeNull()
  expect(host.querySelector('[aria-label="Python 后置脚本"]')).not.toBeNull()
  ;[...host.querySelectorAll('button')].find(button => button.textContent.includes('插入示例')).click()
  await settle()
  expect(state.value.code).toContain('ctx.log("existing")')
  expect(state.value.code).toContain('body = ctx.response.json()')
  expect(getScriptDatabaseConnections).not.toHaveBeenCalled()
})
