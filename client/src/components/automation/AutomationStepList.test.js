// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AutomationDetailPanel from './AutomationDetailPanel.vue'
let app, host
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  host = document.createElement('div'); document.body.append(host)
})
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
const task = { id: 1, project_id: 1, name: 'Scenario', status: 1, permissions: { update: true, execute: true } }
const steps = [
  { id: 1, step_type: 'if', name: '检查用户', config: { left: '{{user}}', operator: 'exists' } },
  { id: 2, parent_id: 1, branch: 'children', step_type: 'wait', name: '等待用户就绪', config: { seconds: 1 } },
  { id: 3, parent_id: 1, branch: 'else', step_type: 'script', name: '创建用户变量', config: { script: { code: 'ctx.variables.set("user", 1)' } } },
  { id: 4, parent_id: 1, branch: 'children', step_type: 'http', name: '读取用户', config: { request: { method: 'GET', url: '/users' } } },
  { id: 5, step_type: 'wait', name: '最后等待', config: { seconds: 2 } },
]
const mount = async props => { app = createApp({ render: () => h(AutomationDetailPanel, { task, cases: steps, ...props }) }); app.use(ElementPlus); app.mount(host); await flush() }
it('keeps IF and ELSE children separate and sorts only within the chosen branch', async () => {
  const reorder = vi.fn(); await mount({ onReorderCases: reorder })
  const branches = host.querySelectorAll('.step-branch')
  expect(branches[0].textContent).toContain('等待用户就绪')
  expect(branches[0].textContent).not.toContain('创建用户变量')
  expect(branches[1].textContent).toContain('创建用户变量')
  host.querySelector('button[aria-label="下移步骤 2"]').click(); await flush()
  expect(reorder).toHaveBeenCalledExactlyOnceWith([steps[0], steps[3], steps[2], steps[1], steps[4]])
  expect(host.querySelector('button[aria-label="上移步骤 3"]').disabled).toBe(true)
  expect(host.querySelector('button[aria-label="下移步骤 3"]').disabled).toBe(true)
})
it('adds a nested step to the correct parent and else branch', async () => {
  const add = vi.fn(); await mount({ onAddStep: add })
  const branch = host.querySelectorAll('.step-branch')[1]
  branch.querySelector('.add-child-button').click(); await flush()
  const pickers = [...document.querySelectorAll('[data-step-kind="wait"]')]
  const visible = pickers.find(button => button.closest('.el-popover')?.style.display !== 'none')
  expect(visible).toBeTruthy()
  visible.click(); await flush()
  expect(add).toHaveBeenCalledExactlyOnceWith({ kind: 'wait', parentId: 1, branch: 'else' })
})
it('renders HTTP-only steps and keeps the configuration draft when the tree refreshes', async () => {
  const state = reactive({ cases: steps })
  app = createApp({ render: () => h(AutomationDetailPanel, { task, cases: state.cases }) }); app.use(ElementPlus); app.mount(host); await flush()
  const name = host.querySelector('[aria-label="场景用例名称"]')
  name.value = 'Draft scenario'; name.dispatchEvent(new Event('input', { bubbles: true })); await flush()
  state.cases = [...steps, { id: 6, step_type: 'group', name: '新分组', config: {} }]; await flush()
  expect(name.value).toBe('Draft scenario')
  expect(host.textContent).toContain('未保存')
  const request = [...host.querySelectorAll('.step-summary')].find(button => button.textContent.includes('读取用户'))
  request.click(); await flush()
  expect(host.querySelector('#step-details-4').textContent).toContain('/users')
})
