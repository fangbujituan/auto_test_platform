// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import VariableInput from './VariableInput.vue'

let app, host
const settle = async () => { await nextTick(); await nextTick(); await nextTick() }
beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })

async function mount(value = '', attrs = {}) {
  const state = reactive({ value, attrs })
  const update = vi.fn(value => { state.value = value })
  const onInput = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(VariableInput, {
    ...state.attrs, modelValue: state.value, 'onUpdate:modelValue': update, onInput,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return { state, update, onInput, input: host.querySelector('input') }
}

it('highlights only complete variable tokens and leaves the real input accessible', async () => {
  const text = 'Bearer {{token}}/users/{{ user.id }}/{{user-id}}'
  const { input } = await mount(text, { 'aria-label': '请求值', placeholder: '参数值', spellcheck: 'false' })
  expect(input.value).toBe(text)
  expect(input.getAttribute('aria-label')).toBe('请求值')
  expect(input.getAttribute('spellcheck')).toBe('false')
  expect(host.querySelector('.variable-input__mirror').getAttribute('aria-hidden')).toBe('true')
  expect(host.querySelector('.variable-input__mirror').textContent).toBe(text)
  expect([...host.querySelectorAll('.variable-reference')].map(node => node.textContent)).toEqual(['{{token}}', '{{ user.id }}', '{{user-id}}'])
  expect(input.style.color).toBe('transparent')
  expect(input.style.caretColor).toBeTruthy()
})

it('keeps placeholder and partial references visible, and highlights a completed reference without moving the caret', async () => {
  const { input, state, update, onInput } = await mount('', { placeholder: '输入 {{变量名}}' })
  expect(input.placeholder).toBe('输入 {{变量名}}')
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  input.value = '/users/{{user/suffix'
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  input.value = '/users/{{user}}/suffix'
  // Inserting the closing braces leaves a collapsed caret before the suffix.
  input.setSelectionRange(15, 15)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
  expect(state.value).toBe('/users/{{user}}/suffix')
  expect(update).toHaveBeenLastCalledWith('/users/{{user}}/suffix')
  expect(onInput).toHaveBeenLastCalledWith('/users/{{user}}/suffix')
  expect(input.selectionStart).toBe(15)
  expect(input.selectionEnd).toBe(15)
  expect(host.querySelector('.variable-reference').textContent).toBe('{{user}}')
  input.setSelectionRange(9, 13)
  input.dispatchEvent(new Event('select', { bubbles: true }))
  await settle()
  expect(input.selectionStart).toBe(9)
  expect(input.selectionEnd).toBe(13)
})

it('tracks the native horizontal scroll and geometry for long values', async () => {
  const { input } = await mount('prefix/' + 'long/'.repeat(40) + '{{token}}')
  host.firstElementChild.getBoundingClientRect = () => ({ left: 10, top: 20, width: 180, height: 32 })
  input.getBoundingClientRect = () => ({ left: 17, top: 24, width: 166, height: 24 })
  input.scrollLeft = 240
  input.dispatchEvent(new Event('scroll'))
  await settle()
  const mirror = host.querySelector('.variable-input__mirror')
  expect(mirror.style.left).toBe('7px')
  expect(mirror.style.top).toBe('4px')
  expect(mirror.style.width).toBe('166px')
  expect(mirror.style.height).toBe('24px')
  expect(host.querySelector('.variable-input__text').style.transform).toBe('translateX(-240px)')
  input.scrollLeft = 0
  input.dispatchEvent(new Event('scroll'))
  await settle()
  expect(host.querySelector('.variable-input__text').style.transform).toBe('translateX(0px)')
})

it('keeps native IME composition and emits the finished value without changing its contents', async () => {
  const { input, state, update } = await mount('{{old}}')
  input.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  await settle()
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  expect(input.style.color).not.toBe('transparent')
  input.value = '{{用户名}}'
  input.dispatchEvent(new InputEvent('input', { bubbles: true, isComposing: true }))
  await settle()
  expect(update).not.toHaveBeenCalled()
  expect(state.value).toBe('{{old}}')
  input.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '名' }))
  await settle()
  expect(state.value).toBe('{{用户名}}')
  expect(input.value).toBe('{{用户名}}')
  expect(host.querySelector('.variable-reference').textContent).toBe('{{用户名}}')
})

it('allows keyboard shortcuts to bubble and forwards normal input attributes', async () => {
  const onKeydown = vi.fn(), onDocumentKeydown = vi.fn()
  const { input } = await mount('{{token}}', { onKeydown, readonly: true, name: 'authorization', autocomplete: 'off' })
  document.addEventListener('keydown', onDocumentKeydown)
  try {
    const event = new KeyboardEvent('keydown', { key: 's', metaKey: true, bubbles: true, cancelable: true })
    input.dispatchEvent(event)
    expect(onKeydown).toHaveBeenCalledOnce()
    expect(onDocumentKeydown).toHaveBeenCalledOnce()
    expect(event.defaultPrevented).toBe(false)
    expect(input.readOnly).toBe(true)
    expect(input.name).toBe('authorization')
    expect(input.autocomplete).toBe('off')
  } finally { document.removeEventListener('keydown', onDocumentKeydown) }
})

it('updates external values and escapes content instead of treating it as HTML', async () => {
  const { input, state } = await mount('plain text', { plain: true })
  expect(host.querySelector('.variable-input--plain')).not.toBeNull()
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  state.value = '<img src=x onerror=alert(1)> {{token}}'
  await settle()
  expect(input.value).toBe(state.value)
  expect(host.querySelector('.variable-input__mirror').textContent).toBe(state.value)
  expect(host.querySelector('img')).toBeNull()
  state.value = 'plain again'
  await settle()
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  expect(input.style.color).not.toBe('transparent')
})

it('does not mirror a masked password value', async () => {
  const { input } = await mount('{{private_value}}', { type: 'password' })
  expect(input.type).toBe('password')
  expect(host.querySelector('.variable-input__mirror')).toBeNull()
  expect(host.textContent).not.toContain('private_value')
})
