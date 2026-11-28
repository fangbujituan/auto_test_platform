// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import RequirementActivity from './RequirementActivity.vue'
const api = vi.hoisted(() => ({ getRequirementComments: vi.fn(), createRequirementComment: vi.fn(), getRequirementActivities: vi.fn() }))
vi.mock('../../api/requirement', () => api)
vi.mock('./RequirementDescription.vue', () => ({ default: { render: () => null } }))
let app, host
const flush = async () => { await Promise.resolve(); await nextTick(); await Promise.resolve(); await nextTick() }
afterEach(() => { app?.unmount(); host?.remove(); vi.clearAllMocks() })
function mount(props = {}) {
  api.getRequirementComments.mockResolvedValue({ data: {items: [], total: 0} })
  api.getRequirementActivities.mockResolvedValue({ data: {items: [], total: 0} })
  host = document.createElement('div'); document.body.append(host)
  const component = ref(null)
  app = createApp({ render: () => h(RequirementActivity, { ref: component, requirementId: 7, projectId: 3, canComment: true, ...props }) })
  const container = defineComponent({ setup: (_props, {slots}) => () => h('div', slots.default?.()) })
  for (const name of ['el-tabs','el-tab-pane','el-skeleton','el-collapse','el-collapse-item']) app.component(name, container)
  app.component('el-input', defineComponent({ props: ['modelValue','disabled'], emits: ['update:modelValue'], setup: (props,{emit,attrs}) => () => h('textarea', { ...attrs, value: props.modelValue, disabled: props.disabled, onInput: event => emit('update:modelValue', event.target.value) }) }))
  app.component('el-button', defineComponent({ props: ['disabled','loading'], setup: (props,{slots,attrs}) => () => h('button',{...attrs,disabled:props.disabled||props.loading},slots.default?.()) }))
  app.component('el-alert', defineComponent({ props:['title'], setup: (props,{slots})=>()=>h('p',[props.title,slots.default?.()]) }))
  app.mount(host)
  return component
}
function typeComment(value) { const input=host.querySelector('textarea'); input.value=value; input.dispatchEvent(new Event('input',{bubbles:true})); return input }
describe('requirement comments', () => {
  it('preserves text on failure and reuses the idempotency key when retrying', async () => {
    api.createRequirementComment.mockRejectedValueOnce(new Error('网络中断')).mockResolvedValueOnce({data:{id:1}})
    const component=mount(); await flush(); typeComment('  请补充边界情况  '); await flush()
    expect(component.value.isDirty).toBe(true)
    expect(await component.value.submit()).toBe(false)
    expect(host.querySelector('textarea').value).toBe('  请补充边界情况  ')
    const first=api.createRequirementComment.mock.calls[0][1]
    expect(first.content).toBe('请补充边界情况')
    expect(await component.value.submit()).toBe(true)
    expect(api.createRequirementComment.mock.calls[1][1].client_request_id).toBe(first.client_request_id)
    expect(host.querySelector('textarea').value).toBe('')
    expect(component.value.isDirty).toBe(false)
  })
  it('uses Ctrl+Enter to submit while plain Enter remains a newline', async () => {
    api.createRequirementComment.mockResolvedValue({data:{id:1}})
    mount(); await flush(); const input=typeComment('评论'); await flush()
    input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true})); await flush()
    expect(api.createRequirementComment).not.toHaveBeenCalled()
    input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',ctrlKey:true,bubbles:true,cancelable:true})); await flush()
    expect(api.createRequirementComment).toHaveBeenCalledTimes(1)
  })
  it('does not offer a composer or submit when comment permission is absent', async () => {
    const component=mount({canComment:false}); await flush()
    expect(host.querySelector('textarea')).toBeNull()
    expect(await component.value.submit()).toBe(false)
    expect(api.createRequirementComment).not.toHaveBeenCalled()
  })
})
