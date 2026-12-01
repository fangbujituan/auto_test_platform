// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ApiScriptEditor from './ApiScriptEditor.vue'
let app, host
beforeEach(() => vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }))
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals() })
it('updates the script immediately and appends examples without replacing existing code', async () => {
  const state = reactive({ value: { code: 'ctx.log("existing")', language: 'python', enabled: true } })
  host = document.createElement('div'); document.body.append(host)
  app = createApp({ render: () => h(ApiScriptEditor, { phase: 'pre', modelValue: state.value,
    'onUpdate:modelValue': value => { state.value = value } }) })
  app.use(ElementPlus); app.mount(host); await nextTick()
  const editor = EditorView.findFromDOM(host.querySelector('.cm-content'))
  editor.dispatch({ changes: { from: editor.state.doc.length, insert: '\nctx.log("latest")' } })
  expect(state.value.code).toContain('latest')
  ;[...host.querySelectorAll('button')].find(button => button.textContent.includes('插入示例')).click()
  await nextTick()
  expect(state.value.code).toContain('existing')
  expect(state.value.code).toContain('ctx.utils.uuid()')
  expect(editor.state.doc.toString()).toBe(state.value.code)
  host.querySelector('.el-switch').click(); await nextTick()
  expect(state.value.enabled).toBe(false)
  expect(state.value.code).toContain('latest')
})
