// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import KeyValueEditor from './KeyValueEditor.vue'
import { parseVariableJson } from '../utils/apiVariables'

let app, host, editor
const settle = async () => { await nextTick(); await nextTick() }
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})
afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('.el-overlay, [id^="el-popper-container-"]').forEach(node => node.remove())
  vi.unstubAllGlobals()
})

async function mount(values = {}, descriptions = {}, { bindDescriptions = true } = {}) {
  const state = reactive({ values, descriptions, instanceKey: 0 })
  const updateValues = vi.fn(value => { state.values = value })
  const updateDescriptions = vi.fn(value => { if (bindDescriptions) state.descriptions = value })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(KeyValueEditor, {
    key: state.instanceKey, ref: value => { editor = value },
    modelValue: state.values, 'onUpdate:modelValue': updateValues,
    ...(bindDescriptions ? { descriptions: state.descriptions } : {}),
    'onUpdate:descriptions': updateDescriptions,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return { state, updateValues, updateDescriptions }
}

function row(key) {
  return [...host.querySelectorAll('.el-table__row')].find(item => item.querySelector('input[placeholder="参数名"]')?.value === key)
}
function field(key, placeholder) { return row(key)?.querySelector(`input[placeholder="${placeholder}"]`) }
async function input(inputElement, text) {
  expect(inputElement).not.toBeNull()
  expect(inputElement).toBeDefined()
  inputElement.value = text
  inputElement.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
}
async function openBulk() {
  [...host.querySelectorAll('button')].find(button => button.textContent.includes('批量编辑')).click()
  await settle()
  return document.querySelector('.bulk-edit-textarea textarea')
}
async function applyBulk(value) {
  const textarea = await openBulk()
  await input(textarea, JSON.stringify(value))
  ;[...document.querySelectorAll('.el-dialog__footer button')].find(button => button.textContent.includes('应用')).click()
  await settle()
}

it('loads saved descriptions and edits only the metadata, including reverting to an empty description', async () => {
  const original = { limit: 10, active: true, tags: ['one'], filter: { status: 0 }, optional: null }
  const { state, updateValues, updateDescriptions } = await mount(original, { limit: '每页数量' })
  expect(field('limit', '参数说明').value).toBe('每页数量')
  expect(field('tags', '参数值').value).toBe('["one"]')
  await input(field('active', '参数说明'), '是否启用')
  expect(state.descriptions).toEqual({ limit: '每页数量', active: '是否启用' })
  expect(updateDescriptions).toHaveBeenLastCalledWith({ limit: '每页数量', active: '是否启用' })
  expect(updateValues).not.toHaveBeenCalled()
  expect(state.values).toEqual(original)
  await input(field('active', '参数说明'), '')
  expect(state.descriptions).toEqual({ limit: '每页数量' })
  expect(updateValues).not.toHaveBeenCalled()
  await input(field('limit', '参数说明'), '新的说明')
  await input(field('limit', '参数说明'), '每页数量')
  expect(state.descriptions).toEqual({ limit: '每页数量' })
})

it('moves the description on rename and removes it when its field is deleted', async () => {
  const { state } = await mount({ old: 'value', untouched: 0 }, { old: '原字段说明', untouched: '不变说明' })
  await input(field('old', '参数名'), 'renamed')
  expect(state.values).toEqual({ renamed: 'value', untouched: 0 })
  expect(state.descriptions).toEqual({ renamed: '原字段说明', untouched: '不变说明' })
  expect(field('renamed', '参数说明').value).toBe('原字段说明')
  ;[...row('renamed').querySelectorAll('button')].find(button => button.textContent.includes('删除')).click()
  await settle()
  expect(state.values).toEqual({ untouched: 0 })
  expect(state.descriptions).toEqual({ untouched: '不变说明' })
  expect(field('', '参数名')).toBeDefined()
})

it('preserves descriptions by field name in bulk edits and removes metadata for deleted names', async () => {
  const { state } = await mount({ keep: 10, remove: 'old' }, { keep: '保留说明', remove: '删除说明' })
  await applyBulk({ keep: 20, added: false, array: [1, 2], object: { ok: true }, nullable: null })
  expect(state.values).toEqual({ keep: 20, added: false, array: [1, 2], object: { ok: true }, nullable: null })
  expect(state.descriptions).toEqual({ keep: '保留说明' })
  expect(field('keep', '参数说明').value).toBe('保留说明')
  expect(field('added', '参数说明').value).toBe('')
  const textarea = await openBulk()
  expect(JSON.parse(textarea.value)).toEqual(state.values)
})

it('keeps typed values and their documentation when bulk JSON is rejected or cancelled', async () => {
  const values = { count: 1, enabled: false, tags: ['a'], config: { code: 0 }, nullable: null }
  const { state, updateValues, updateDescriptions } = await mount(values, { count: '数量' })
  const textarea = await openBulk()
  expect(JSON.parse(textarea.value)).toEqual(values)
  await input(textarea, '["not an object"]')
  ;[...document.querySelectorAll('.el-dialog__footer button')].find(button => button.textContent.includes('应用')).click()
  await settle()
  expect(document.querySelector('.bulk-edit-error').textContent).toContain('请提供 JSON 对象')
  expect(updateValues).not.toHaveBeenCalled()
  expect(updateDescriptions).not.toHaveBeenCalled()
  ;[...document.querySelectorAll('.el-dialog__footer button')].find(button => button.textContent.includes('取消')).click()
  await settle()
  expect(state.values).toEqual(values)
  expect(state.descriptions).toEqual({ count: '数量' })
})

it('restores saved documentation after remount and handles external value and description reloads', async () => {
  const { state, updateValues, updateDescriptions } = await mount({ name: 'first' }, { name: '初始说明' })
  await input(field('name', '参数说明'), '已保存说明')
  state.instanceKey += 1
  await settle()
  expect(field('name', '参数说明').value).toBe('已保存说明')
  updateValues.mockClear()
  updateDescriptions.mockClear()
  state.values = { second: false }
  state.descriptions = { second: '另一字段说明' }
  await settle()
  expect(row('name')).toBeUndefined()
  expect(field('second', '参数值').value).toBe('false')
  expect(field('second', '参数说明').value).toBe('另一字段说明')
  state.descriptions = {}
  await settle()
  expect(field('second', '参数说明').value).toBe('')
  expect(updateValues).not.toHaveBeenCalled()
  expect(updateDescriptions).not.toHaveBeenCalled()
})

it('does not lose newer edits or unnamed drafts when a save reset is followed by a model echo', async () => {
  const { state } = await mount({ name: 'first' }, { name: '保存时说明' })
  await input(field('name', '参数说明'), '保存期间新说明')
  await input(field('', '参数说明'), '尚未命名的说明')
  editor.resetInitialization()
  await input(field('name', '参数值'), 'second')
  expect(state.values).toEqual({ name: 'second' })
  expect(state.descriptions).toEqual({ name: '保存期间新说明' })
  expect(field('name', '参数说明').value).toBe('保存期间新说明')
  expect(field('', '参数说明').value).toBe('尚未命名的说明')
  // A cloned save response must not rebuild the rows when the values are equal.
  state.values = { ...state.values }
  state.descriptions = { ...state.descriptions }
  editor.resetInitialization()
  await settle()
  expect(field('', '参数说明').value).toBe('尚未命名的说明')
  expect(field('name', '参数说明').value).toBe('保存期间新说明')
})

it('keeps unnamed descriptions local until a key is provided, without putting metadata in HTTP values', async () => {
  const { state, updateValues } = await mount()
  await input(field('', '参数说明'), '先写说明')
  expect(host.textContent).toContain('填写参数名后保存说明')
  expect(state.values).toEqual({})
  expect(state.descriptions).toEqual({})
  expect(updateValues).not.toHaveBeenCalled()
  await input(field('', '参数名'), 'new_key')
  expect(state.values).toEqual({ new_key: '' })
  expect(state.descriptions).toEqual({ new_key: '先写说明' })
  expect(host.textContent).not.toContain('填写参数名后保存说明')
  await input(field('new_key', '参数值'), 'new value')
  expect(state.values).toEqual({ new_key: 'new value' })
  expect(state.descriptions).toEqual({ new_key: '先写说明' })
})

it('remains usable for existing callers without a descriptions binding', async () => {
  const { state, updateDescriptions } = await mount({ key: 'value' }, {}, { bindDescriptions: false })
  await input(field('key', '参数说明'), '本地说明')
  await input(field('key', '参数值'), 'edited')
  editor.resetInitialization()
  await settle()
  expect(field('key', '参数说明').value).toBe('本地说明')
  expect(state.values).toEqual({ key: 'edited' })
  expect(updateDescriptions).toHaveBeenLastCalledWith({ key: '本地说明' })
  expect(state.descriptions).toEqual({})
})

it('preserves variable references in numeric and boolean fields until execution', async () => {
  const { state } = await mount({ count: 10, active: true, list: [], data: {} }, { count: '数量' })
  await input(field('count', '参数值'), '{{ total-count }}')
  await input(field('active', '参数值'), '{{feature.enabled}}')
  await input(field('list', '参数值'), '["{{item_id}}"]')
  await input(field('data', '参数值'), '{"id":"{{user_id}}"}')
  expect(state.values).toEqual({ count: '{{ total-count }}', active: '{{feature.enabled}}', list: ['{{item_id}}'], data: { id: '{{user_id}}' } })
  expect(state.descriptions).toEqual({ count: '数量' })
  expect(parseVariableJson((await openBulk()).value)).toEqual(state.values)
})

it('highlights value references and supports bare references inside object/array and bulk fields', async () => {
  const { state } = await mount({ data: {}, list: [] }, { data: '说明 {{unhighlighted}}' })
  await input(field('data', '参数值'), '{"id":{{user_id}}}')
  await input(field('list', '参数值'), '[{{item_id}}]')
  expect(state.values).toEqual({ data: { id: '{{user_id}}' }, list: ['{{item_id}}'] })
  expect([...host.querySelectorAll('.variable-reference')].map(node => node.textContent)).toEqual(['{{user_id}}', '{{item_id}}'])
  expect(field('data', '参数说明').value).toBe('说明 {{unhighlighted}}')
  const textarea = await openBulk()
  expect(textarea.value).toContain('"id": {{user_id}}')
  await input(textarea, '{"data":{"id":{{next_id}}},"added":{{payload}}}')
  ;[...document.querySelectorAll('.el-dialog__footer button')].find(button => button.textContent.includes('应用')).click()
  await settle()
  expect(state.values).toEqual({ data: { id: '{{next_id}}' }, added: '{{payload}}' })
  expect(state.descriptions).toEqual({ data: '说明 {{unhighlighted}}' })
  const second = await openBulk()
  await input(second, '{{whole_object}}')
  ;[...document.querySelectorAll('.el-dialog__footer button')].find(button => button.textContent.includes('应用')).click()
  await settle()
  expect(document.querySelector('.bulk-edit-error').textContent).toContain('请提供 JSON 对象')
  expect(state.values).toEqual({ data: { id: '{{next_id}}' }, added: '{{payload}}' })
})
