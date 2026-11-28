// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ResponseBodyViewer from './ResponseBodyViewer.vue'

let app, host
const clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  if (clipboardDescriptor) Object.defineProperty(navigator, 'clipboard', clipboardDescriptor)
  else delete navigator.clipboard
  vi.unstubAllGlobals()
})

async function mount(text, json = true) {
  const props = reactive({ text, json })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(ResponseBodyViewer, props) })
  app.mount(host)
  await settle()
  return props
}

describe('response code viewer', () => {
  it('highlights JSON without altering large numbers, duplicate keys, escapes or HTML-like text', async () => {
    const source = String.raw`{
  "id": 900719925474099312345,
  "id": 1.2300,
  "text": "<img src=x onerror=alert(1)> \u0061",
  "nested": {
    "ok": true
  }
}`
    await mount(source)
    expect([...host.querySelectorAll('.cm-line')].map(line => line.textContent).join('\n')).toBe(source)
    expect([...host.querySelectorAll('.code-json-key')].map(node => node.textContent)).toContain('"id"')
    expect(host.querySelector('.code-json-number').textContent).toBe('900719925474099312345')
    expect(host.querySelector('.code-json-string').textContent).toContain('<img src=x')
    expect(host.querySelector('img')).toBeNull()
    expect(host.querySelectorAll('.cm-indent-guide').length).toBeGreaterThan(0)
    expect(host.querySelector('[role="textbox"]').getAttribute('aria-readonly')).toBe('true')
  })

  it('copies the full supplied response with an icon inside the code box', async () => {
    const text = '{"id":900719925474099312345,"text":"raw\\nvalue"}\r\n'
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    await mount(text)
    const button = host.querySelector('.response-code-box .copy-button')
    expect(button.getAttribute('aria-label')).toBe('复制响应体')
    expect(button.textContent).toBe('')
    expect(button.querySelector('svg[aria-hidden="true"]')).not.toBeNull()
    button.click()
    await settle()
    expect(writeText).toHaveBeenCalledExactlyOnceWith(text)
    expect(host.querySelector('[role="status"]').textContent).toBe('已复制')
  })

  it('clears stale feedback and JSON decorations when switching to a plain-text response', async () => {
    let resolve
    const writeText = vi.fn(() => new Promise(done => { resolve = done }))
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const props = await mount('{\n  "ok": true\n}')
    host.querySelector('.copy-button').click()
    await settle()
    props.text = '<html>not JSON</html>'
    props.json = false
    await settle()
    resolve()
    await settle()
    expect(host.querySelector('[role="status"]')).toBeNull()
    expect(host.querySelector('.copy-button').disabled).toBe(false)
    expect(host.querySelector('.code-json-key')).toBeNull()
    expect(host.querySelector('.cm-indent-guide')).toBeNull()
    expect(host.querySelector('.cm-content').textContent).toBe(props.text)
  })

  it('keeps keyboard selection within the response and allows manual copy on clipboard failure', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true, value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) }
    })
    await mount('{\n  "message": "你好"\n}')
    host.querySelector('.copy-button').click()
    await settle()
    const content = host.querySelector('.cm-content')
    expect(document.activeElement).toBe(content)
    expect(host.querySelector('[role="status"]').textContent).toContain('已选中响应体')
    const event = new KeyboardEvent('keydown', { key: 'a', ctrlKey: true, bubbles: true, cancelable: true })
    content.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
  })
})
