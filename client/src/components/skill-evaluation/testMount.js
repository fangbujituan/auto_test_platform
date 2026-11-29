import { createApp, defineComponent, h, nextTick } from 'vue'

export const Slot = defineComponent({ setup: (_, { slots }) => () => h('div', [slots.default?.(), slots.footer?.()]) })
const Dialog = defineComponent({ props: ['modelValue', 'title'], setup: (props, { slots }) => () => props.modelValue ? h('section', { 'data-dialog': props.title }, [slots.default?.(), slots.footer?.()]) : null })
export async function settle() { for (let index = 0; index < 16; index++) { await Promise.resolve(); await nextTick() } }
export function installComponents(app) {
  app.config.warnHandler = () => {}
  app.directive('loading', () => {})
  for (const name of ['ElForm', 'ElFormItem', 'ElTabs', 'ElTabPane', 'ElCheckboxGroup', 'ElRadioGroup']) app.component(name, Slot)
  app.component('ElDialog', Dialog); app.component('ElDrawer', Dialog)
  app.component('ElButton', defineComponent({ props: ['disabled', 'loading'], setup: (props, { slots, attrs }) => () => h('button', { ...attrs, disabled: props.disabled || props.loading }, slots.default?.()) }))
  app.component('ElTag', Slot)
  app.component('ElAlert', defineComponent({ props: ['title', 'description'], setup: (props, { slots }) => () => h('aside', [props.title, props.description, slots.default?.()]) }))
  app.component('ElEmpty', defineComponent({ props: ['description'], setup: props => () => h('p', props.description) }))
  app.component('ElTable', defineComponent({ props: ['data'], setup: props => () => h('div', { 'data-table': '' }, JSON.stringify(props.data)) }))
  app.component('ElTableColumn', defineComponent({ render: () => null }))
  app.component('ElInput', defineComponent({ props: ['modelValue', 'type'], emits: ['update:modelValue'], setup: (props, { emit, attrs }) => () => h(props.type === 'textarea' ? 'textarea' : 'input', { ...attrs, value: props.modelValue, onInput: event => emit('update:modelValue', event.target.value) }) }))
  app.component('ElInputNumber', defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], setup: (props, { emit }) => () => h('input', { type: 'number', value: props.modelValue, onInput: event => emit('update:modelValue', Number(event.target.value)) }) }))
  app.component('ElSelect', defineComponent({ props: ['modelValue'], emits: ['update:modelValue', 'change'], setup: (props, { emit, slots, attrs }) => () => h('select', { ...attrs, value: props.modelValue, onChange: event => { emit('update:modelValue', event.target.value); emit('change', event.target.value) } }, [h('option', { value: '' }, '请选择'), slots.default?.()]) }))
  app.component('ElOption', defineComponent({ props: ['value', 'label', 'disabled'], setup: props => () => h('option', { value: props.value, disabled: props.disabled }, props.label) }))
  app.component('ElCheckbox', defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], setup: (props, { emit, slots }) => () => h('label', [h('input', { type: 'checkbox', checked: props.modelValue === true, onChange: event => emit('update:modelValue', event.target.checked) }), slots.default?.()]) }))
  app.component('ElRadioButton', Slot)
}
export function mountComponent(component, props, router) {
  const app = createApp(component, props)
  installComponents(app)
  if (router) app.use(router)
  const container = document.createElement('div'); document.body.append(container)
  const vm = app.mount(container)
  return { vm, container, dispose() { app.unmount(); container.remove() } }
}
