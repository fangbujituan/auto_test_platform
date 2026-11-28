// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApiDetailPanel from './ApiDetailPanel.vue'

vi.mock('./KeyValueEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('./JsonEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('./ResponseBodyViewer.vue', () => ({ default: { render: () => null } }))

let app, host
const listeners = []
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})
afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('[id^="el-popper-container-"]').forEach(node => node.remove())
  listeners.splice(0).forEach(listener => document.removeEventListener('keydown', listener))
  vi.unstubAllGlobals()
})

async function mount(isCase = true) {
  const editableApi = reactive({ name: '正常下单', method: 'POST', base_url: 'https://example.test', path: '/orders',
    description: '', status: 1, params: {}, headers: {}, body: {}, body_type: 'json' })
  const send = vi.fn(), saveAsCase = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(ApiDetailPanel, {
    editableApi, isCase, responseData: { statusCode: 0, body: null },
    apiData: { id: 1, created_at: '2026-11-28 10:00:00', updated_at: '2026-11-28 11:00:00' },
    caseBreadcrumbs: [{ id: 'folder_1', type: 'folder', name: '电商' },
      { id: 'folder_2', type: 'folder', name: '订单模块' }, { id: 'api_1', type: 'api', name: '创建订单' }],
    onSend: send, onSaveAsCase: saveAsCase,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return { editableApi, send, saveAsCase }
}

async function editName(value) {
  host.querySelector('.case-name-button').click()
  await settle()
  const input = host.querySelector('.case-name-editor')
  expect(document.activeElement).toBe(input)
  expect(input.selectionStart).toBe(0)
  expect(input.selectionEnd).toBe(input.value.length)
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
  return input
}

function observeSaveShortcut(editableApi) {
  const savedName = vi.fn()
  const listener = event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      savedName(editableApi.name)
    }
  }
  listeners.push(listener)
  document.addEventListener('keydown', listener)
  return savedName
}

describe('interface case detail layout and name editing', () => {
  it('shows the full breadcrumb above the request and only Send in the case toolbar', async () => {
    const { send } = await mount()
    const breadcrumb = host.querySelector('.case-breadcrumb')
    expect(breadcrumb.nextElementSibling.classList.contains('api-request-bar')).toBe(true)
    expect([...breadcrumb.querySelectorAll('li')].map(node => node.textContent)).toEqual(['电商', '订单模块', '创建订单', '正常下单'])
    expect(breadcrumb.querySelectorAll('.case-breadcrumb-separator')).toHaveLength(3)
    expect(host.querySelector('.api-save-btn')).toBeNull()
    const meta = host.querySelector('.api-meta-line')
    expect(meta.querySelector('.api-name-input')).toBeNull()
    expect(meta.querySelector('.folder-select')).toBeNull()
    expect([...meta.querySelectorAll('.meta-info')].map(node => node.textContent.trim())).toEqual([
      '创建 2026-11-28 10:00:00', '修改 2026-11-28 11:00:00',
    ])
    expect(meta.firstElementChild.classList.contains('meta-info')).toBe(true)
    expect(meta.querySelector('.status-badge').textContent.trim()).toBe('启用')
    host.querySelector('.glass-send-btn').click()
    expect(send).toHaveBeenCalledOnce()
  })

  it('retains the source API name, folder selector and Save as case action', async () => {
    const { saveAsCase } = await mount(false)
    expect(host.querySelector('.case-breadcrumb')).toBeNull()
    expect(host.querySelector('.api-name-input')).not.toBeNull()
    expect(host.querySelector('.folder-select')).not.toBeNull()
    host.querySelector('.api-save-btn').click()
    expect(saveAsCase).toHaveBeenCalledOnce()
  })

  it('keeps an edited name as a local draft on blur without invoking save', async () => {
    const { editableApi, saveAsCase } = await mount()
    const savedName = observeSaveShortcut(editableApi)
    const input = await editName('  修改后的名称  ')
    input.blur()
    await settle()
    expect(editableApi.name).toBe('修改后的名称')
    expect(host.querySelector('.case-name-button').textContent).toBe('修改后的名称')
    expect(savedName).not.toHaveBeenCalled()
    expect(saveAsCase).not.toHaveBeenCalled()
  })

  it.each(['ctrlKey', 'metaKey'])('lets %s+S reach the page save handler while the name input is focused', async modifier => {
    const { editableApi } = await mount()
    const savedName = observeSaveShortcut(editableApi)
    const input = await editName('  快捷键重命名  ')
    const event = new KeyboardEvent('keydown', { key: 's', [modifier]: true, bubbles: true, cancelable: true })
    input.dispatchEvent(event)
    await settle()
    expect(event.defaultPrevented).toBe(true)
    expect(savedName).toHaveBeenCalledExactlyOnceWith('快捷键重命名')
    expect(host.querySelector('.case-name-editor')).toBeNull()
    expect(document.activeElement).toBe(host.querySelector('.case-name-button'))
  })

  it('restores the draft from before editing on Escape', async () => {
    const { editableApi } = await mount()
    editableApi.name = '之前未保存的名称'
    await settle()
    const input = await editName('放弃的名称')
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
    await settle()
    expect(editableApi.name).toBe('之前未保存的名称')
    expect(host.querySelector('.case-name-button').textContent).toBe('之前未保存的名称')
  })

  it('keeps a blank name editable so the page can reject an empty save', async () => {
    const { editableApi } = await mount()
    const input = await editName('   ')
    input.blur()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    await settle()
    expect(editableApi.name.trim()).toBe('')
    expect(host.querySelector('.case-name-editor')).toBe(input)
    expect(input.getAttribute('aria-invalid')).toBe('true')
  })

  it('does not end Chinese input composition on Enter and exits editing on a later Enter without saving', async () => {
    const { editableApi } = await mount()
    const savedName = observeSaveShortcut(editableApi)
    const input = await editName('中文用例')
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true }))
    await settle()
    expect(host.querySelector('.case-name-editor')).toBe(input)
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }))
    await settle()
    expect(host.querySelector('.case-name-button').textContent).toBe('中文用例')
    expect(savedName).not.toHaveBeenCalled()
  })
})
