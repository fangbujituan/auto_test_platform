// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import AutomationDetailPanel from './AutomationDetailPanel.vue'
import AutomationRunDialog from './AutomationRunDialog.vue'
import { validateAutomation, executeAutomation } from '../../api/automation'
vi.mock('../../api/automation', () => ({ validateAutomation: vi.fn(), executeAutomation: vi.fn() }))
let app, host
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  host = document.createElement('div'); document.body.append(host)
})
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
const task = () => ({ id: 1, name: 'Saved', project_id: 1, status: 1, permissions: { update: true, execute: true } })
const steps = () => [
  { id: 11, enabled: true, ref: { kind: 'api', id: 21, api_id: 21, name: 'Get token', method: 'GET', path: '/token' } },
  { id: 12, enabled: false, ref: { kind: 'case', id: 32, api_id: 22, name: 'Check order', method: 'POST', path: '/orders', assertions: 2, pre_script: true } },
  { id: 13, enabled: true, ref: { kind: 'api', id: 23, missing: true } }
]
const mountDetail = async props => {
  app = createApp({ render: () => h(AutomationDetailPanel, { task: task(), ...props }) })
  app.use(ElementPlus); app.mount(host); await flush()
}
const buttonWithText = text => [...host.querySelectorAll('button')].find(node => node.textContent.trim() === text)

it('updates step enablement with the original row and a boolean', async () => {
  const cases = steps(), onToggleStep = vi.fn()
  await mountDetail({ cases, onToggleStep })
  const checkboxes = host.querySelectorAll('.step-list input[type="checkbox"]')
  expect(host.textContent).toContain('已启用 2 项')
  checkboxes[0].click(); await flush()
  expect(onToggleStep).toHaveBeenLastCalledWith(cases[0], false)
  checkboxes[1].click(); await flush()
  expect(onToggleStep).toHaveBeenLastCalledWith(cases[1], true)
  expect(cases.map(row => row.enabled)).toEqual([true, false, true])
})

it('reorders the complete step list without dropping disabled or missing steps', async () => {
  const cases = steps(), onReorderCases = vi.fn()
  await mountDetail({ cases, onReorderCases })
  expect(host.querySelector('button[aria-label="上移步骤 1"]').disabled).toBe(true)
  expect(host.querySelector('button[aria-label="下移步骤 3"]').disabled).toBe(true)
  host.querySelector('button[aria-label="下移步骤 1"]').click(); await flush()
  expect(onReorderCases).toHaveBeenCalledExactlyOnceWith([cases[1], cases[0], cases[2]])
  expect(cases.map(row => row.id)).toEqual([11, 12, 13])
})

it('expands request evidence and links to the correct source without linking missing resources', async () => {
  await mountDetail({ cases: steps() })
  const summaries = host.querySelectorAll('.step-summary')
  expect(summaries[1].getAttribute('aria-expanded')).toBe('false')
  summaries[1].click(); await flush()
  const detail = host.querySelector('#step-details-12')
  expect(summaries[1].getAttribute('aria-expanded')).toBe('true')
  expect(detail.textContent).toContain('/orders')
  expect(detail.textContent).toContain('2 条断言')
  expect(detail.textContent).toContain('前置脚本')
  expect(detail.querySelector('a').getAttribute('href')).toBe('/projects/1?api_id=22&case_id=32')
  summaries[2].click(); await flush()
  expect(host.querySelector('#step-details-13').textContent).toContain('关联资源不存在或已停用')
  expect(host.querySelector('#step-details-13 a')).toBeNull()
  summaries[1].click(); await flush()
  expect(host.querySelector('#step-details-12')).toBeNull()
})

it('allows read-only inspection while blocking edits and execution', async () => {
  const callbacks = { onSave: vi.fn(), onExecute: vi.fn(), onToggleStep: vi.fn(), onReorderCases: vi.fn() }
  await mountDetail({ task: { ...task(), permissions: { update: false, execute: false } }, cases: steps(), ...callbacks })
  expect(host.querySelector('input[placeholder="任务名称"]').disabled).toBe(true)
  expect(host.querySelector('textarea').disabled).toBe(true)
  expect([...host.querySelectorAll('.config-form input')].every(input => input.disabled)).toBe(true)
  const controls = [
    ...host.querySelectorAll('.step-list input[type="checkbox"], .step-actions button'),
    host.querySelector('.add-step-button'), buttonWithText('运行'), buttonWithText('保存')
  ]
  for (const control of controls) {
    expect(control.disabled).toBe(true)
    control.click()
  }
  await flush()
  for (const callback of Object.values(callbacks)) expect(callback).not.toHaveBeenCalled()
  host.querySelector('.step-summary').click(); await flush()
  expect(host.querySelector('#step-details-11').textContent).toContain('/token')
})

it('saves edited details together with all existing execution and advanced settings', async () => {
  const onSave = vi.fn()
  await mountDetail({
    task: { ...task(), description: 'Before', folder_id: 7, trigger_type: 'cron', cron_expression: '0 9 * * *', environment_id: 8, loop_count: 3, interval_seconds: 1.5, fail_strategy: 'stop' },
    onSave
  })
  const name = host.querySelector('input[placeholder="任务名称"]')
  name.value = 'Updated scenario'; name.dispatchEvent(new Event('input', { bubbles: true }))
  const description = host.querySelector('textarea')
  description.value = 'Updated description'; description.dispatchEvent(new Event('input', { bubbles: true }))
  await flush()
  buttonWithText('保存').click(); await flush()
  expect(onSave).toHaveBeenCalledExactlyOnceWith({
    name: 'Updated scenario', description: 'Updated description', folder_id: 7, status: 1,
    trigger_type: 'cron', cron_expression: '0 9 * * *', environment_id: 8,
    loop_count: 3, interval_seconds: 1.5, fail_strategy: 'stop'
  })
})

it('keeps the unsaved draft while step data refreshes', async () => {
  const state = reactive({ task: task(), cases: [] })
  let panel
  app = createApp({ render: () => h(AutomationDetailPanel, { ...state, ref: value => { panel = value } }) })
  app.use(ElementPlus); app.mount(host); await flush()
  const name = host.querySelector('input[placeholder="任务名称"]')
  name.value = 'Draft'; name.dispatchEvent(new Event('input', { bubbles: true })); await flush()
  state.cases = [{ id: 1, enabled: true, ref: { kind: 'api', name: 'Source' } }]; await flush()
  expect(panel.dirty).toBe(true)
  expect(panel.getDraft().name).toBe('Draft')
  expect(host.textContent).toContain('未保存')
})
it('blocks execution if saving the draft fails', async () => {
  const saveDraft = vi.fn().mockResolvedValue(false)
  app = createApp({ render: () => h(AutomationRunDialog, { visible: true, task: task(), projectId: 1, dirty: true, environments: [], saveDraft }) })
  app.use(ElementPlus); app.mount(host); await flush()
  const button = [...document.querySelectorAll('button')].find(node => node.textContent.trim() === '保存并执行')
  button.click(); await flush()
  expect(saveDraft).toHaveBeenCalledOnce()
  expect(validateAutomation).not.toHaveBeenCalled()
  expect(executeAutomation).not.toHaveBeenCalled()
})
it('does not submit when preflight returns invalid', async () => {
  validateAutomation.mockResolvedValue({ data: { valid: false, errors: [{ field_path: 'requests[0]', message: '缺少断言' }] } })
  app = createApp({ render: () => h(AutomationRunDialog, { visible: true, task: task(), projectId: 1, dirty: false, environments: [] }) })
  app.use(ElementPlus); app.mount(host); await flush()
  const button = [...document.querySelectorAll('button')].find(node => node.textContent.trim() === '执行已保存版本')
  button.click(); await flush()
  expect(executeAutomation).not.toHaveBeenCalled()
  expect(document.body.textContent).toContain('缺少断言')
})

it('renders missing legacy evidence as unknown and keeps a real zero duration', async () => {
  const { default: AutomationReport } = await import('./AutomationReport.vue')
  app = createApp({ render: () => h(AutomationReport, { report: { id: 1, status: 'completed', duration: 0, details: [] } }) })
  app.use(ElementPlus); app.mount(host); await flush()
  expect(host.textContent).toContain('无法判断为验证通过')
  expect(host.textContent).toContain('历史版本未采集')
  expect(host.textContent).toContain('0.00s')
  expect(host.textContent).toContain('blocked')
})
