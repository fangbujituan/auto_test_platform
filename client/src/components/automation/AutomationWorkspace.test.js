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
