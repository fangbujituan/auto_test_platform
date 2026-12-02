// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AutomationScenarioPicker from './AutomationScenarioPicker.vue'
import { getAutomationSources } from '../../api/automation'
vi.mock('../../api/automation', () => ({ getAutomationSources: vi.fn() }))
let app, host
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
beforeEach(() => { vi.resetAllMocks(); vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }); host = document.createElement('div'); document.body.append(host) })
afterEach(() => { app?.unmount(); host?.remove(); document.body.innerHTML = ''; vi.unstubAllGlobals() })
async function mount(props) { app = createApp({ render: () => h(AutomationScenarioPicker, props) }); app.use(ElementPlus); app.mount(host); await flush(); await flush() }
const button = text => [...document.querySelectorAll('button')].find(node => node.textContent.trim() === text)
const row = name => [...document.querySelectorAll('.el-table__row')].find(node => node.textContent.includes(name))
it('fetches real scenarios and prevents selecting the current scenario', async () => {
  getAutomationSources.mockResolvedValue({ data: [{ id: 1, name: '当前场景' }, { id: 2, name: '复用场景' }], total: 2 })
  const confirm = vi.fn(); await mount({ visible: true, projectId: 7, excludeTaskId: 1, mode: 'reference', onConfirm: confirm })
  expect(getAutomationSources).toHaveBeenCalledWith(7, { kind: 'scenario', keyword: '', page: 1, per_page: 20 })
  row('当前场景').click(); await flush(); expect(button('添加引用').disabled).toBe(true)
  row('复用场景').click(); await flush(); button('添加引用').click(); expect(confirm).toHaveBeenCalledWith(2)
})
it('ignores a late response from a previously opened project', async () => {
  let finish; getAutomationSources.mockImplementationOnce(() => new Promise(resolve => { finish = resolve })).mockResolvedValueOnce({ data: [{ id: 3, name: '新项目场景' }], total: 1 })
  const props = reactive({ visible: true, projectId: 1, mode: 'import' }); await mount(props)
  props.projectId = 2; await flush(); await flush()
  finish({ data: [{ id: 1, name: '过期场景' }], total: 1 }); await flush()
  expect(document.body.textContent).toContain('新项目场景'); expect(document.body.textContent).not.toContain('过期场景')
})
it('shows errors with a working retry and keeps confirmation disabled', async () => {
  getAutomationSources.mockRejectedValueOnce(new Error('暂时无法查询')).mockResolvedValueOnce({ data: [{ id: 2, name: '恢复场景' }], total: 1 })
  await mount({ visible: true, projectId: 1 })
  expect(document.body.textContent).toContain('暂时无法查询'); expect(button('添加引用').disabled).toBe(true)
  button('重试').click(); await flush(); await flush(); expect(document.body.textContent).toContain('恢复场景')
})
