// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import AutomationAddStepPopover from './AutomationAddStepPopover.vue'
let app, host
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
beforeEach(() => { vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }); host = document.createElement('div'); document.body.append(host) })
afterEach(() => { app?.unmount(); host?.remove(); document.body.innerHTML = ''; vi.unstubAllGlobals() })
it('opens the chooser, emits the chosen kind, and prevents interaction when disabled', async () => {
  const selected = vi.fn(); const props = reactive({ disabled: false, onSelect: selected })
  app = createApp({ render: () => h(AutomationAddStepPopover, props) }); app.use(ElementPlus); app.mount(host); await flush()
  host.querySelector('button').click(); await flush()
  expect(document.querySelectorAll('[data-step-kind]').length).toBe(13)
  document.querySelector('[data-step-kind="if"]').click(); await flush()
  expect(selected).toHaveBeenCalledWith('if')
  props.disabled = true; await flush(); expect(host.querySelector('button').disabled).toBe(true)
  document.querySelector('[data-step-kind="http"]').click(); expect(selected).toHaveBeenCalledOnce()
})
