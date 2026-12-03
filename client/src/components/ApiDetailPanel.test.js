// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApiDetailPanel from './ApiDetailPanel.vue'
import RequestCurlBlock from './RequestCurlBlock.vue'

vi.mock('./KeyValueEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('./JsonEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('./ResponseBodyViewer.vue', () => ({ __esModule: true, default: { render: () => null } }))

let app, host
const listeners = []
const clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})
afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('[id^="el-popper-container-"]').forEach(node => node.remove())
  listeners.splice(0).forEach(listener => document.removeEventListener('keydown', listener))
  if (clipboardDescriptor) Object.defineProperty(navigator, 'clipboard', clipboardDescriptor)
  else delete navigator.clipboard
  window.getSelection()?.removeAllRanges()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function mount(isCase = true, response = {}, options = {}) {
  const editableApi = reactive({ name: '正常下单', method: 'POST', base_url: 'https://example.test', path: '/orders',
    description: '', status: 1, params: {}, headers: {}, body: {}, body_type: 'json' })
  const send = vi.fn(), save = vi.fn(), saveAsCase = vi.fn()
  const state = reactive({ isNew: false, saving: false, testing: false, ...options })
  const responseData = reactive({ statusCode: 0, body: null, ...response })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(ApiDetailPanel, {
    editableApi, isCase, responseData,
    apiData: { id: 1, created_at: '2026-11-28 10:00:00', updated_at: '2026-11-28 11:00:00' },
    ...state,
    caseBreadcrumbs: [{ id: 'folder_1', type: 'folder', name: '电商' },
      { id: 'folder_2', type: 'folder', name: '订单模块' }, { id: 'api_1', type: 'api', name: '创建订单' }],
    onSend: send, onSave: save, onSaveAsCase: saveAsCase,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return { editableApi, send, save, saveAsCase, responseData, state }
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
  it('highlights URL references and preserves their literal text when edited', async () => {
    const { editableApi } = await mount(false)
    editableApi.base_url = 'https://{{host}}'
    editableApi.path = '/users/{{user_id}}'
    await settle()
    const baseUrl = host.querySelector('input[aria-label="基础 URL"]')
    const path = host.querySelector('input[aria-label="接口路径"]')
    expect(baseUrl.value).toBe('https://{{host}}')
    expect(path.value).toBe('/users/{{user_id}}')
    expect([...host.querySelectorAll('.api-request-bar .variable-reference')].map(node => node.textContent)).toEqual(['{{host}}', '{{user_id}}'])
    path.value = '/orders/{{order.id}}'
    path.dispatchEvent(new Event('input', { bubbles: true }))
    await settle()
    expect(editableApi.path).toBe('/orders/{{order.id}}')
    expect(path.closest('.variable-input').querySelector('.variable-reference').textContent).toBe('{{order.id}}')
  })

  it('shows the full breadcrumb above the request and only Send in the case toolbar', async () => {
    const { send } = await mount()
    const breadcrumb = host.querySelector('.case-breadcrumb')
    expect(breadcrumb.nextElementSibling.classList.contains('api-request-bar')).toBe(true)
    expect([...breadcrumb.querySelectorAll('li')].map(node => node.textContent)).toEqual(['电商', '订单模块', '创建订单', '正常下单'])
    expect(breadcrumb.querySelectorAll('.case-breadcrumb-separator')).toHaveLength(3)
    expect(host.querySelector('.api-save-btn')).toBeNull()
    expect(host.querySelector('.api-save-interface-btn')).toBeNull()
    expect(host.querySelector('.api-draft-hint')).toBeNull()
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
    expect(host.querySelector('.api-save-interface-btn')).toBeNull()
    expect(host.querySelector('.api-draft-hint')).toBeNull()
    host.querySelector('.api-save-btn').click()
    expect(saveAsCase).toHaveBeenCalledOnce()
  })

  it('offers explicit saving for a draft and only offers Save as case after the API is saved', async () => {
    const { send, save, saveAsCase, state } = await mount(false, {}, { isNew: true, apiData: null })
    const saveButton = host.querySelector('.api-save-interface-btn')
    expect(saveButton.textContent.trim()).toBe('保存接口')
    expect(host.querySelector('.api-meta-line .api-draft-hint').textContent).toBe('未保存 · 发送仅用于调试，保存接口后可保存为用例')
    expect(host.querySelector('.api-save-btn')).toBeNull()
    saveButton.click()
    expect(save).toHaveBeenCalledOnce()
    expect(send).not.toHaveBeenCalled()
    expect(saveAsCase).not.toHaveBeenCalled()
    state.isNew = false
    await settle()
    expect(host.querySelector('.api-save-interface-btn')).toBeNull()
    expect(host.querySelector('.api-draft-hint')).toBeNull()
    expect(host.querySelector('.api-save-btn')).not.toBeNull()
    host.querySelector('.api-save-btn').click()
    expect(saveAsCase).toHaveBeenCalledOnce()
  })

  it('disables draft actions during saving and restores them when saving finishes', async () => {
    const { send, save, saveAsCase, state } = await mount(false, {}, { isNew: true, saving: true, apiData: null })
    for (const selector of ['.glass-send-btn', '.api-save-interface-btn']) {
      const button = host.querySelector(selector)
      expect(button.disabled).toBe(true)
      button.click()
    }
    expect(host.querySelector('.api-save-interface-btn').classList.contains('is-loading')).toBe(false)
    expect(host.querySelector('.api-save-btn')).toBeNull()
    expect(send).not.toHaveBeenCalled()
    expect(save).not.toHaveBeenCalled()
    expect(saveAsCase).not.toHaveBeenCalled()
    state.saving = false
    await settle()
    host.querySelector('.glass-send-btn').click()
    host.querySelector('.api-save-interface-btn').click()
    expect(send).toHaveBeenCalledOnce()
    expect(save).toHaveBeenCalledOnce()
    expect(host.querySelector('.api-save-btn')).toBeNull()
    expect(saveAsCase).not.toHaveBeenCalled()
  })

  it('keeps Save as case disabled without displaying the interface save spinner', async () => {
    const { saveAsCase } = await mount(false, {}, { saving: true })
    const button = host.querySelector('.api-save-btn')
    expect(button.disabled).toBe(true)
    expect(button.classList.contains('is-loading')).toBe(false)
    button.click()
    expect(saveAsCase).not.toHaveBeenCalled()
  })

  it.each([false, true])('allows sending an existing resource while saving for isCase=%s', async isCase => {
    const { send, state } = await mount(isCase, {}, { saving: true })
    const button = host.querySelector('.glass-send-btn')
    expect(button.disabled).toBe(false)
    button.click()
    expect(send).toHaveBeenCalledOnce()
    state.testing = true
    await settle()
    expect(button.disabled).toBe(true)
    button.click()
    expect(send).toHaveBeenCalledOnce()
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

describe('request cURL in response Info', () => {
  const request = () => ({
    method: 'POST', url: 'https://example.test/orders?version=1', params: { version: 1 },
    headers: { 'Content-Type': 'application/json', Authorization: 'Bearer executed-test-token' },
    body: false, body_type: 'json', body_provided: true, body_bytes: 'false', url_includes_params: true,
  })

  const openInfo = async () => {
    [...host.querySelectorAll('.response-tabs [role="tab"]')].find(node => node.textContent.trim() === 'Info').click()
    await settle()
  }

  function clipboard(writeText) {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  }

  it.each([false, true])('shows and copies the executed request below Info for isCase=%s', async isCase => {
    const sent = request(), writeText = vi.fn().mockResolvedValue()
    clipboard(writeText)
    const { editableApi } = await mount(isCase, { statusCode: 200, body: false, requestInfo: sent, info: { request: sent } })
    await openInfo()
    const block = host.querySelector('.request-curl-block')
    expect(host.querySelector('.response-info').lastElementChild).toBe(block)
    const command = block.querySelector('.curl-command').textContent
    expect(command).toContain("'POST'")
    expect(command).toContain("'https://example.test/orders?version=1'")
    expect(command.match(/version=1/g)).toHaveLength(1)
    expect(command).toContain("'false'")
    expect(command).toContain('Authorization: Bearer executed-test-token')
    expect([...host.querySelectorAll('.info-block')].find(node => node.textContent.includes('请求体 (Body)')).querySelector('pre').textContent).toBe('false')
    expect(block.textContent).not.toContain('脱敏')
    const toolbar = block.querySelector('.curl-toolbar')
    const codeBox = block.querySelector('.curl-code-box')
    const copyButton = codeBox.querySelector('.curl-copy-button')
    expect(toolbar.textContent.trim()).toBe('cURL')
    expect(toolbar.contains(copyButton)).toBe(false)
    expect(copyButton.textContent.trim()).toBe('')
    expect(copyButton.getAttribute('aria-label')).toBe('复制 cURL')
    expect(copyButton.getAttribute('title')).toBe('复制 cURL')
    expect(copyButton.classList.contains('code-copy-button')).toBe(true)
    expect(copyButton.querySelector('svg[aria-hidden="true"]')).not.toBeNull()
    expect([...codeBox.querySelectorAll('.curl-string')].map(node => node.textContent)).toEqual([
      "'POST'", "'https://example.test/orders?version=1'", "'Content-Type: application/json'",
      "'Authorization: Bearer executed-test-token'", "'false'",
    ])
    expect(codeBox.querySelector('.curl-command code').firstElementChild.classList.contains('curl-string')).toBe(false)

    editableApi.method = 'DELETE'
    editableApi.path = '/changed-after-send'
    editableApi.body = { changed: true }
    editableApi.headers = { Authorization: 'Bearer changed-draft-token' }
    await settle()
    expect(block.querySelector('.curl-command').textContent).toBe(command)
    copyButton.click()
    await settle()
    expect(writeText).toHaveBeenCalledExactlyOnceWith(command)
    expect(block.querySelector('[role="status"]').textContent).toBe('已复制')
    expect(toolbar.contains(block.querySelector('[role="status"]'))).toBe(false)
    expect(codeBox.contains(block.querySelector('[role="status"]'))).toBe(false)
    expect(codeBox.querySelector('.curl-copy-button')).toBe(copyButton)
  })

  it('renders quoted HTML and multiline payloads as selectable text without changing the command', async () => {
    const command = "curl --url 'https://example.test/' \\\n  --data-raw '<img src=x onerror=alert(1)>\n<script>literal</script>'"
    host = document.createElement('div')
    document.body.append(host)
    app = createApp({ render: () => h(RequestCurlBlock, { command }) })
    app.mount(host)
    await settle()
    const preview = host.querySelector('.curl-command')
    expect(preview.textContent).toBe(command)
    expect(preview.querySelectorAll('img, script')).toHaveLength(0)
    expect([...preview.querySelectorAll('.curl-string')].map(node => node.textContent)).toEqual([
      "'https://example.test/'", "'<img src=x onerror=alert(1)>\n<script>literal</script>'",
    ])
    preview.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', ctrlKey: true, bubbles: true, cancelable: true }))
    expect(window.getSelection().toString()).toBe(command)
  })

  it('does not add a redaction warning for an older request containing a placeholder', async () => {
    const sent = { ...request(), headers: { Authorization: '<redacted>' } }
    await mount(false, { requestInfo: sent, info: { request: sent } })
    await openInfo()
    const block = host.querySelector('.request-curl-block')
    expect(block.querySelector('.curl-command').textContent).toContain('Authorization: <redacted>')
    expect(block.textContent).not.toContain('脱敏')
  })

  it('does not invent a command before sending and identifies a configuration fallback', async () => {
    const { responseData } = await mount(false)
    await openInfo()
    expect(host.querySelector('.request-curl-block')).toBeNull()
    responseData.requestInfo = { method: 'GET', url: 'https://example.test/search', params: { q: '中文 & a' }, body_type: 'none' }
    await settle()
    const block = host.querySelector('.request-curl-block')
    expect(block.textContent).toContain('根据发送时的配置生成')
    expect(block.querySelector('.curl-command').textContent).toContain('q=%E4%B8%AD%E6%96%87+%26+a')
  })

  it('selects only the command for manual copying when clipboard access fails', async () => {
    clipboard(vi.fn().mockRejectedValue(new Error('clipboard denied')))
    const sent = request()
    await mount(true, { requestInfo: sent, info: { request: sent } })
    await openInfo()
    host.querySelector('.curl-copy-button').click()
    await settle()
    const preview = host.querySelector('.curl-command')
    expect(document.activeElement).toBe(preview)
    expect(window.getSelection().toString()).toBe(preview.textContent)
    expect(host.querySelector('.curl-copy-feedback').textContent).toContain('请按 ⌘C 或 Ctrl+C 复制')
    expect(host.querySelector('.curl-copy-button').disabled).toBe(false)
    expect(host.querySelector('.curl-toolbar').contains(host.querySelector('.curl-copy-feedback'))).toBe(false)
    expect(host.querySelector('.curl-code-box').contains(host.querySelector('.curl-copy-feedback'))).toBe(false)
  })

  it('includes parameters from a failed request whose URL was not prepared yet', async () => {
    const attempted = { method: 'GET', url: 'https://example.test/search', params: { page: 2 },
      body_provided: false, url_includes_params: false }
    await mount(false, { statusCode: 0, requestInfo: attempted, info: { request: attempted, error: { type: 'timeout' } } })
    await openInfo()
    expect(host.querySelector('.curl-command').textContent).toContain('https://example.test/search?page=2')
  })

  it('explains when a request cannot be represented without changing its meaning', async () => {
    const sent = { ...request(), method: 'HEAD' }
    await mount(true, { requestInfo: sent, info: { request: sent } })
    await openInfo()
    expect(host.querySelector('.curl-unavailable').textContent).toContain('暂无法完整转换为 cURL')
    expect(host.querySelector('.curl-copy-button').disabled).toBe(true)
  })

  it('does not display editor values when a historical run has no actual request snapshot', async () => {
    await mount(false, { statusCode: 200, body: {}, info: { request_snapshot_available: false },
      requestInfo: null, requestSnapshotUnavailable: true })
    await openInfo()
    expect(host.querySelector('.info-url').textContent).toBe('—')
    expect(host.querySelector('.curl-unavailable').textContent).toContain('未保留本次执行的完整请求快照')
    expect(host.querySelector('.curl-copy-button').disabled).toBe(true)
    expect(host.querySelector('.curl-command')).toBeNull()
  })

  it('clears copy feedback when a new response arrives before clipboard completion', async () => {
    let finishCopy
    clipboard(vi.fn(() => new Promise(resolve => { finishCopy = resolve })))
    const sent = request()
    const { responseData } = await mount(false, { requestInfo: sent, info: { request: sent } })
    await openInfo()
    host.querySelector('.curl-copy-button').click()
    await settle()
    expect(host.querySelector('.curl-copy-button').disabled).toBe(true)
    const nextRequest = { method: 'GET', url: 'https://example.test/new-response', body_provided: false }
    responseData.requestInfo = nextRequest
    responseData.info = { request: nextRequest }
    await settle()
    finishCopy()
    await settle()
    expect(host.querySelector('.curl-command').textContent).toContain('/new-response')
    expect(host.querySelector('.curl-copy-feedback')).toBeNull()
    expect(host.querySelector('.curl-copy-button').disabled).toBe(false)
  })

  it.each(['resolve', 'reject'])('ignores clipboard %s after the cURL block is unmounted', async outcome => {
    vi.useFakeTimers()
    let resolveCopy, rejectCopy
    clipboard(vi.fn(() => new Promise((resolve, reject) => { resolveCopy = resolve; rejectCopy = reject })))
    host = document.createElement('div')
    document.body.append(host)
    app = createApp({ render: () => h(RequestCurlBlock, { command: "curl --url 'https://example.test/orders'" }) })
    app.mount(host)
    host.querySelector('.curl-copy-button').click()
    await settle()
    app.unmount()
    app = null
    if (outcome === 'resolve') resolveCopy()
    else rejectCopy(new Error('clipboard denied'))
    await settle()
    expect(host.querySelector('[role="status"]')).toBeNull()
    expect(window.getSelection().toString()).toBe('')
    expect(vi.getTimerCount()).toBe(0)
  })
})
