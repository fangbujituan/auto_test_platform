// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ApiTabs from './ApiTabs.vue'

let app, host
const originalScrollIntoView = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollIntoView')
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() })
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('[id^="el-popper-container-"]').forEach(node => node.remove())
  if (originalScrollIntoView) Object.defineProperty(Element.prototype, 'scrollIntoView', originalScrollIntoView)
  else delete Element.prototype.scrollIntoView
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function mount(tabs, activeTabId = tabs[0].id) {
  const state = reactive({ tabs, activeTabId })
  const select = vi.fn(), close = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(ApiTabs, {
    tabs: state.tabs, activeTabId: state.activeTabId, onSelect: select, onClose: close,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return { state, select, close }
}

const tabElements = () => [...host.querySelectorAll('.tab-item')]

it('shows saving next to the corresponding tab title and keeps it there when selection changes', async () => {
  const { state } = await mount([
    { id: 'api_1', name: '保存中的接口', method: 'POST', modified: true, saving: true },
    { id: 'api_2', name: '另一个接口', method: 'GET', modified: true },
  ])
  const [savingTab, otherTab] = tabElements()
  const indicator = savingTab.querySelector('[role="status"]')
  expect(indicator.getAttribute('aria-label')).toBe('保存中')
  expect(indicator.title).toBe('保存中')
  expect(savingTab.querySelector('.tab-title').nextElementSibling).toBe(indicator)
  expect(savingTab.querySelector('.tab-dot')).toBeNull()
  expect(otherTab.querySelector('.tab-saving')).toBeNull()
  expect(otherTab.querySelector('.tab-dot')).not.toBeNull()

  state.activeTabId = 'api_2'
  await settle()
  expect(savingTab.classList.contains('active')).toBe(false)
  expect(otherTab.classList.contains('active')).toBe(true)
  expect(savingTab.querySelector('[aria-label="保存中"]')).toBe(indicator)
  expect(otherTab.querySelector('.tab-saving')).toBeNull()
})

it('clears saving and the dirty marker after a successful save', async () => {
  const { state } = await mount([{ id: 'api_1', name: '接口', method: 'GET', modified: true, saving: true }])
  state.tabs[0].saving = false
  state.tabs[0].modified = false
  await settle()
  expect(host.querySelector('.tab-saving')).toBeNull()
  expect(host.querySelector('.tab-dot')).toBeNull()
  expect(host.querySelector('.tab-title').textContent).toBe('接口')
})

it('restores the unsaved marker if saving fails or newer edits remain', async () => {
  const { state } = await mount([{ id: 'case_1', name: '接口用例', method: 'POST', modified: true, saving: true }])
  state.tabs[0].saving = false
  await settle()
  expect(host.querySelector('.tab-saving')).toBeNull()
  const marker = host.querySelector('.tab-dot')
  expect(marker.getAttribute('aria-label')).toBe('未保存')
  expect(marker.title).toBe('有未保存的修改')
  expect(host.querySelector('.tab-title').nextElementSibling).toBe(marker)
})

it('shows existing unsaved state for draft tabs without requiring a saving field', async () => {
  const { state } = await mount([
    { id: 'new_1', name: '新建接口', method: 'GET', isNew: true, modified: true },
    { id: 'api_1', name: '已保存接口', method: 'GET', modified: false },
  ])
  const [draft, saved] = tabElements()
  expect(draft.querySelector('.tab-new-icon')).not.toBeNull()
  expect(draft.querySelector('[aria-label="未保存"]')).not.toBeNull()
  expect(saved.querySelector('.tab-dot')).toBeNull()
  state.tabs[0].saving = true
  await settle()
  expect(draft.querySelector('[aria-label="保存中"]')).not.toBeNull()
  expect(draft.querySelector('.tab-dot')).toBeNull()
})

it('preserves selection and close confirmation behavior while showing save status', async () => {
  const confirm = vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm')
  const { select, close } = await mount([
    { id: 'api_1', name: '接口', method: 'GET', modified: true, saving: true },
    { id: 'api_2', name: '已保存接口', method: 'GET', modified: false },
  ])
  const [savingTab, otherTab] = tabElements()
  savingTab.querySelector('.tab-saving').click()
  expect(select).toHaveBeenCalledExactlyOnceWith('api_1')
  savingTab.querySelector('.tab-close').click()
  await settle()
  expect(confirm).toHaveBeenCalledOnce()
  expect(close).toHaveBeenCalledWith('api_1')
  expect(select).toHaveBeenCalledTimes(1)
  otherTab.querySelector('.tab-close').click()
  expect(close).toHaveBeenCalledWith('api_2')
  expect(confirm).toHaveBeenCalledOnce()
  expect(select).toHaveBeenCalledTimes(1)
})
