// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import { EditorView } from '@codemirror/view'
import { redo, undo } from '@codemirror/commands'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import JsonEditor from './JsonEditor.vue'

let app, host, component
const listeners = []
const clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
const rangeRectsDescriptor = Object.getOwnPropertyDescriptor(Range.prototype, 'getClientRects')
const rangeBoundsDescriptor = Object.getOwnPropertyDescriptor(Range.prototype, 'getBoundingClientRect')
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  Object.defineProperty(Range.prototype, 'getClientRects', { configurable: true, value: () => [] })
  Object.defineProperty(Range.prototype, 'getBoundingClientRect', { configurable: true, value: () => new DOMRect() })
})

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  listeners.splice(0).forEach(listener => window.removeEventListener('keydown', listener))
  if (clipboardDescriptor) Object.defineProperty(navigator, 'clipboard', clipboardDescriptor)
  else delete navigator.clipboard
  if (rangeRectsDescriptor) Object.defineProperty(Range.prototype, 'getClientRects', rangeRectsDescriptor)
  else delete Range.prototype.getClientRects
  if (rangeBoundsDescriptor) Object.defineProperty(Range.prototype, 'getBoundingClientRect', rangeBoundsDescriptor)
  else delete Range.prototype.getBoundingClientRect
  window.getSelection()?.removeAllRanges()
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

async function mount(value = {}, placeholder = '', options = {}) {
  const model = reactive({ value, placeholder, mode: 'json', draftState: null, instanceKey: 0, ...options })
  const updates = vi.fn(value => { model.value = value })
  const validity = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(JsonEditor, {
    key: model.instanceKey, ref: value => { component = value },
    modelValue: model.value, placeholder: model.placeholder, mode: model.mode, draftState: model.draftState,
    plain: true, 'onUpdate:modelValue': updates, onValidity: validity,
    'onUpdate:draftState': value => { model.draftState = value },
  }) })
  app.mount(host)
  await settle()
  return { model, updates, validity, view: EditorView.findFromDOM(host.querySelector('.cm-editor')) }
}

function edit(view, text, anchor = text.length) {
  view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text },
    selection: { anchor }, userEvent: 'input' })
}

function clipboard(writeText) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
}

describe('editable request JSON', () => {
  it.each([
    ['{{payload}}', '{{payload}}'],
    ['{"id":{{user_id}}}', { id: '{{user_id}}' }],
    ['{"id": {{ user_id }}, "items": [{{item-list}}, false]}', { id: '{{ user_id }}', items: ['{{item-list}}', false] }],
  ])('accepts unquoted reference values: %s', async (text, value) => {
    const { view, model, updates, validity } = await mount({ old: true })
    edit(view, text)
    expect(component.flush()).toBe(true)
    await settle()
    expect(updates).toHaveBeenCalledExactlyOnceWith(value)
    expect(model.value).toEqual(value)
    expect(validity).toHaveBeenLastCalledWith(true)
    expect(host.querySelector('[role="alert"]')).toBeNull()
    expect(view.state.doc.toString()).toBe(text)
    expect(model.draftState).toBeNull()
  })

  it.each([
    { text: '"{{payload}}"', value: '{{payload}}' },
    { text: '{"id":"{{ user_id }}","object":"{{data.object}}","list":["{{item-list}}"]}',
      value: { id: '{{ user_id }}', object: '{{data.object}}', list: ['{{item-list}}'] } },
  ])('keeps quoted JSON references for server-side resolution: $text', async ({ text, value }) => {
    const { view, model, validity } = await mount()
    edit(view, text)
    expect(component.flush()).toBe(true)
    await settle()
    expect(model.value).toEqual(value)
    expect(validity).toHaveBeenLastCalledWith(true)
    expect(model.draftState).toBeNull()
    expect(view.state.doc.toString()).toBe(text)
  })

  it('restores an invalid draft across remounts and clears it after correction', async () => {
    const { view, model, updates, validity } = await mount({ old: true })
    edit(view, '{"id":{{user_id}}')
    expect(component.flush()).toBe(false)
    model.instanceKey += 1
    await settle()
    const restored = EditorView.findFromDOM(host.querySelector('.cm-editor'))
    expect(restored.state.doc.toString()).toBe('{"id":{{user_id}}')
    expect(component.flush()).toBe(false)
    expect(updates).not.toHaveBeenCalled()
    edit(restored, '{"id":{{user_id}}}')
    expect(component.flush()).toBe(true)
    await settle()
    expect(model.value).toEqual({ id: '{{user_id}}' })
    expect(model.draftState).toBeNull()
    expect(validity).toHaveBeenLastCalledWith(true)
  })

  it('displays stored references without quotes and restores them after switching tabs', async () => {
    const { view, model } = await mount({ id: '{{user_id}}', text: 'Bearer {{token}}' })
    expect(view.state.doc.toString()).toBe('{\n  "id": {{user_id}},\n  "text": "Bearer {{token}}"\n}')
    model.instanceKey += 1
    await settle()
    expect(EditorView.findFromDOM(host.querySelector('.cm-editor')).state.doc.toString()).toBe(view.state.doc.toString())
    expect(model.value).toEqual({ id: '{{user_id}}', text: 'Bearer {{token}}' })
  })

  it('marks only references blue in JSON and Raw, and updates marks without changing typed text', async () => {
    const { view, model } = await mount({ id: '{{user_id}}', text: 'Bearer {{token}}' })
    const highlighted = () => Array.from(host.querySelectorAll('.code-variable-reference'), node => node.textContent).join('')
    expect(highlighted()).toBe('{{user_id}}{{token}}')
    edit(view, '{"id": {{other}}, "text": "ordinary"}')
    expect(highlighted()).toBe('{{other}}')
    expect(component.flush()).toBe(true)
    await settle()
    model.mode = 'raw'
    await settle()
    edit(view, 'Bearer {{token}}')
    expect(highlighted()).toBe('{{token}}')
    expect(component.flush()).toBe(true)
    await settle()
    expect(model.value).toBe('Bearer {{token}}')
    edit(view, 'Bearer token')
    expect(highlighted()).toBe('')
  })

  it('keeps JSON key colors after bare references and leaves template-like keys literal', async () => {
    const { view } = await mount({ first: '{{id}}', second: '{{value}}', '{{key}}': 'literal' })
    const keys = () => Array.from(host.querySelectorAll('.code-json-key'), node => node.textContent)
    expect(keys()).toEqual(['"first"', '"second"', '"{{key}}"'])
    expect(Array.from(host.querySelectorAll('.code-variable-reference'), node => node.textContent)).toEqual(['{{id}}', '{{value}}'])
    edit(view, '{"a": {{id}}, "b": [1, true, null], "c": "hello"}')
    expect(keys()).toEqual(['"a"', '"b"', '"c"'])
    expect(host.querySelector('.code-json-number').textContent).toBe('1')
  })

  it('edits Raw text without JSON quoting or parsing and can switch back to JSON mode', async () => {
    const { view, model, validity } = await mount('token={{token}}', '', { mode: 'raw' })
    expect(view.state.doc.toString()).toBe('token={{token}}')
    expect(view.contentDOM.getAttribute('aria-label')).toBe('请求原始正文')
    edit(view, 'Hello {{ user_name }}\nnot JSON')
    expect(component.flush()).toBe(true)
    await settle()
    expect(model.value).toBe('Hello {{ user_name }}\nnot JSON')
    expect(validity).toHaveBeenLastCalledWith(true)
    expect(host.querySelector('[role="alert"]')).toBeNull()
    model.mode = 'json'
    await settle()
    expect(view.state.doc.toString()).toBe(JSON.stringify(model.value))
    expect(view.contentDOM.getAttribute('aria-label')).toBe('请求 JSON')
  })

  it('uses an editable JSON surface with the shared token classes, indentation guides and copy icon', async () => {
    const { view } = await mount({ nested: { name: 'value', count: 3, enabled: true } })
    expect(host.querySelector('textarea')).toBeNull()
    expect(view.contentDOM.getAttribute('contenteditable')).toBe('true')
    expect(view.contentDOM.getAttribute('aria-label')).toBe('请求 JSON')
    expect(host.querySelector('.code-json-key').textContent).toBe('"nested"')
    expect(host.querySelector('.code-json-string').textContent).toBe('"value"')
    expect(host.querySelector('.code-json-number').textContent).toBe('3')
    expect(host.querySelector('.cm-indent-guide')).not.toBeNull()
    expect(host.querySelector('.json-code-box .json-copy-button svg')).not.toBeNull()
  })

  it('debounces parsing for 500 ms and preserves the draft, caret and undo history after its own model update', async () => {
    const { view, model, updates } = await mount({ count: 0 })
    const original = view.state.doc.toString()
    const draft = '{  "count" : 1 }\n'
    edit(view, draft, 7)
    await vi.advanceTimersByTimeAsync(499)
    expect(updates).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    await settle()
    expect(model.value).toEqual({ count: 1 })
    expect(updates).toHaveBeenCalledOnce()
    expect(view.state.doc.toString()).toBe(draft)
    expect(view.state.selection.main.anchor).toBe(7)
    expect(undo(view)).toBe(true)
    expect(view.state.doc.toString()).toBe(original)
    expect(redo(view)).toBe(true)
    expect(view.state.doc.toString()).toBe(draft)
  })

  it('flushes on blur immediately and cancels the pending debounce', async () => {
    const { view, updates } = await mount()
    edit(view, '{"saved":true}')
    view.contentDOM.dispatchEvent(new FocusEvent('blur'))
    expect(updates).toHaveBeenCalledExactlyOnceWith({ saved: true })
    await vi.advanceTimersByTimeAsync(500)
    expect(updates).toHaveBeenCalledOnce()
  })

  it.each([
    { text: 'false', value: false }, { text: '0', value: 0 }, { text: '""', value: '' },
    { text: 'null', value: null }, { text: '[1, false]', value: [1, false] }
  ])('accepts $text as both an initial model and an edited JSON value', async ({ text, value }) => {
    const { view, model, updates } = await mount(value)
    expect(view.state.doc.toString()).toBe(JSON.stringify(value, null, 2))
    const draft = `  ${text}  `
    edit(view, draft)
    await vi.advanceTimersByTimeAsync(500)
    await settle()
    expect(updates).toHaveBeenCalledExactlyOnceWith(value)
    expect(model.value).toEqual(value)
    expect(view.state.doc.toString()).toBe(draft)
  })

  it('keeps invalid JSON as a draft, shows the parse error, and emits an empty object for blank input', async () => {
    const { view, updates } = await mount({ old: true })
    edit(view, '{invalid')
    await vi.advanceTimersByTimeAsync(500)
    expect(updates).not.toHaveBeenCalled()
    expect(view.state.doc.toString()).toBe('{invalid')
    expect(host.querySelector('[role="alert"]').textContent).toContain('JSON 格式错误')
    edit(view, ' \n  ')
    await vi.advanceTimersByTimeAsync(500)
    await settle()
    expect(updates).toHaveBeenCalledExactlyOnceWith({})
    expect(host.querySelector('[role="alert"]')).toBeNull()
    expect(view.state.doc.toString()).toBe(' \n  ')
  })

  it('replaces externally switched data and discards the previous draft timer and undo history', async () => {
    const { view, model, updates } = await mount({ old: true })
    edit(view, '{"stale":1}')
    model.value = { external: [2, 3] }
    await settle()
    expect(view.state.doc.toString()).toBe(JSON.stringify(model.value, null, 2))
    expect(undo(view)).toBe(false)
    await vi.advanceTimersByTimeAsync(500)
    expect(updates).not.toHaveBeenCalled()
  })

  it.each(['ctrlKey', 'metaKey'])('synchronizes the draft before %s+S reaches the page save handler', async modifier => {
    const { view, model, updates } = await mount()
    const save = vi.fn(() => model.value)
    const listener = event => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') save()
    }
    listeners.push(listener)
    window.addEventListener('keydown', listener)
    edit(view, '{"latest":42}')
    const event = new KeyboardEvent('keydown', { key: 's', [modifier]: true, bubbles: true, cancelable: true })
    view.contentDOM.dispatchEvent(event)
    expect(updates).toHaveBeenCalledExactlyOnceWith({ latest: 42 })
    expect(save).toHaveReturnedWith({ latest: 42 })
    expect(event.defaultPrevented).toBe(false)
    await vi.advanceTimersByTimeAsync(500)
    expect(updates).toHaveBeenCalledOnce()
  })

  it('updates the placeholder without changing an empty draft', async () => {
    const { view, model } = await mount({}, 'initial placeholder')
    edit(view, '')
    model.placeholder = 'updated placeholder'
    await settle()
    expect(view.state.doc.toString()).toBe('')
    expect(host.querySelector('.cm-placeholder').textContent).toBe('updated placeholder')
  })

  it.each([
    { modifier: 'ctrlKey', shift: false }, { modifier: 'metaKey', shift: false },
    { modifier: 'ctrlKey', shift: true }, { modifier: 'metaKey', shift: true }
  ])('sends the latest model on $modifier+Enter (shift=$shift) without inserting a blank line', async ({ modifier, shift }) => {
    const { view, model, updates } = await mount()
    const send = vi.fn(() => model.value)
    const listener = event => {
      if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') send()
    }
    listeners.push(listener)
    window.addEventListener('keydown', listener)
    const draft = '{ "latest": 42 }'
    view.focus()
    edit(view, draft, 5)
    const event = new KeyboardEvent('keydown', { key: 'Enter', [modifier]: true, shiftKey: shift,
      bubbles: true, cancelable: true })
    view.contentDOM.dispatchEvent(event)
    expect(updates).toHaveBeenCalledExactlyOnceWith({ latest: 42 })
    expect(send).toHaveReturnedWith({ latest: 42 })
    expect(view.state.doc.toString()).toBe(draft)
    expect(view.state.selection.main.anchor).toBe(5)
    expect(event.defaultPrevented).toBe(false)
    await vi.advanceTimersByTimeAsync(500)
    expect(updates).toHaveBeenCalledOnce()
  })

  it('copies the exact current draft, including unfinished JSON, and keeps feedback outside the code box', async () => {
    const writeText = vi.fn().mockResolvedValue()
    clipboard(writeText)
    const { view, updates } = await mount()
    const draft = '{  "unfinished":\n'
    edit(view, draft)
    host.querySelector('.json-copy-button').click()
    await settle()
    expect(writeText).toHaveBeenCalledExactlyOnceWith(draft)
    expect(updates).not.toHaveBeenCalled()
    expect(host.querySelector('[role="status"]').textContent).toBe('已复制')
    expect(host.querySelector('.json-code-box').contains(host.querySelector('[role="status"]'))).toBe(false)
  })

  it('selects the editor document for manual copying after clipboard failure', async () => {
    clipboard(vi.fn().mockRejectedValue(new Error('clipboard denied')))
    const { view } = await mount({ value: false })
    host.querySelector('.json-copy-button').click()
    await settle()
    expect(view.hasFocus).toBe(true)
    expect(view.state.selection.main.from).toBe(0)
    expect(view.state.selection.main.to).toBe(view.state.doc.length)
    expect(host.querySelector('[role="status"]').textContent).toContain('请按 ⌘C 或 Ctrl+C 复制')
    expect(host.querySelector('.json-copy-button').disabled).toBe(false)
  })

  it('ignores old clipboard completion after the document changes', async () => {
    let finishCopy
    clipboard(vi.fn(() => new Promise(resolve => { finishCopy = resolve })))
    const { view } = await mount()
    host.querySelector('.json-copy-button').click()
    edit(view, '{"new":1}')
    finishCopy()
    await settle()
    expect(host.querySelector('[role="status"]')).toBeNull()
    expect(host.querySelector('.json-copy-button').disabled).toBe(false)
  })

  it('cleans up validation and ignores clipboard completion after unmount', async () => {
    let finishCopy
    clipboard(vi.fn(() => new Promise(resolve => { finishCopy = resolve })))
    const { view, updates } = await mount()
    edit(view, '{"stale":1}')
    host.querySelector('.json-copy-button').click()
    app.unmount()
    app = null
    finishCopy()
    await vi.advanceTimersByTimeAsync(3000)
    expect(updates).not.toHaveBeenCalled()
    expect(host.querySelector('.cm-editor')).toBeNull()
    expect(host.querySelector('[role="status"]')).toBeNull()
    expect(vi.getTimerCount()).toBe(0)
  })
})
