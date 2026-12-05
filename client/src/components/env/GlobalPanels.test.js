// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus, { ElMessageBox } from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import GlobalVariablesPanel from './GlobalVariablesPanel.vue'
import GlobalParamsPanel from './GlobalParamsPanel.vue'

const api = vi.hoisted(() => ({
  getGlobalVariables: vi.fn(), createGlobalVariable: vi.fn(),
  updateGlobalVariable: vi.fn(), deleteGlobalVariable: vi.fn(),
  getGlobalParams: vi.fn(), createGlobalParam: vi.fn(),
  updateGlobalParam: vi.fn(), deleteGlobalParam: vi.fn(),
}))
vi.mock('../../api/envVariable', () => api)

let app, host, editor
const settle = async () => { await nextTick(); await nextTick() }

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm')
  api.getGlobalVariables.mockResolvedValue({ data: [
    { id: 1, name: 'base_url', value: 'https://example.test' },
    { id: 2, name: 'api_token', value: 'test-secret-value' },
  ] })
  api.getGlobalParams.mockResolvedValue({ data: [
    { id: 3, name: 'Accept', value: 'application/json', description: '响应格式' },
    { id: 4, name: 'Authorization', value: 'Bearer {{token}}', description: '请求认证' },
  ] })
  api.updateGlobalVariable.mockResolvedValue({ data: {} })
  api.updateGlobalParam.mockResolvedValue({ data: {} })
  api.deleteGlobalVariable.mockResolvedValue({ data: {} })
  api.deleteGlobalParam.mockResolvedValue({ data: {} })
  let createdId = 10
  api.createGlobalVariable.mockImplementation(async () => ({ data: { id: createdId++ } }))
  api.createGlobalParam.mockImplementation(async () => ({ data: { id: createdId++ } }))
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('.el-overlay, .el-message, [id^="el-popper-container-"]').forEach(node => node.remove())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function mount(component, expectedRows = 3) {
  const state = reactive({ disabled: false })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(component, { ...state, projectId: 12, ref: value => { editor = value } }) })
  app.use(ElementPlus)
  app.mount(host)
  await vi.waitFor(() => expect(host.querySelectorAll('.el-table__row')).toHaveLength(expectedRows))
  return state
}

async function input(element, value) {
  expect(element).toBeTruthy()
  element.value = value
  element.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
}

function findRow(name) {
  return [...host.querySelectorAll('.el-table__row')].find(row => row.querySelector('input')?.value === name)
}

it('saves changed global variables even when a search hides them', async () => {
  await mount(GlobalVariablesPanel)
  expect(host.querySelector('button[aria-label="保存变量"]')).toBeNull()
  await input(findRow('base_url').querySelector('input[aria-label="变量值"]'), 'https://updated.example.test')
  await input(host.querySelector('input[aria-label="搜索变量名称"]'), 'api_token')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
  expect(editor.pendingCount).toBe(1)
  expect(api.updateGlobalVariable).not.toHaveBeenCalled()
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateGlobalVariable).toHaveBeenCalledExactlyOnceWith(12, 1, {
    name: 'base_url', value: 'https://updated.example.test',
  })
  expect(editor.isDirty).toBe(false)
})

it('shows variable values as plain text and limits searches to variable names', async () => {
  await mount(GlobalVariablesPanel)
  expect(findRow('api_token').querySelector('input[aria-label="变量值"]').type).toBe('text')
  expect(findRow('base_url').querySelector('input[aria-label="变量值"]').type).toBe('text')
  expect(host.querySelector('.el-input__password')).toBeNull()
  await input(host.querySelector('input[aria-label="搜索变量名称"]'), 'test-secret-value')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(1)
  expect(findRow('api_token')).toBeUndefined()
  expect(findRow('').querySelector('input[placeholder="添加变量"]')).toBeTruthy()
  await input(host.querySelector('input[aria-label="搜索变量名称"]'), '')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(3)
  expect(findRow('api_token').querySelector('input[aria-label="变量值"]').type).toBe('text')
  expect(findRow('api_token').querySelector('input[aria-label="变量值"]').value).toBe('test-secret-value')
})

it('stages a matching Header deletion after two clicks and saves it with edited descriptions', async () => {
  await mount(GlobalParamsPanel)
  expect(host.querySelector('button[aria-label="保存参数"]')).toBeNull()
  expect(findRow('Authorization').querySelector('input[aria-label="参数值"]').type).toBe('text')
  await input(host.querySelector('input[aria-label="搜索参数名称或说明"]'), '请求认证')
  const deleteButton = findRow('Authorization').querySelector('button[aria-label="删除参数"]')
  deleteButton.click()
  await settle()
  expect(deleteButton.getAttribute('aria-label')).toBe('确认删除参数')
  expect(findRow('Authorization')).toBeTruthy()
  expect(editor.pendingCount).toBe(0)
  expect(api.deleteGlobalParam).not.toHaveBeenCalled()
  deleteButton.click()
  await settle()
  expect(findRow('Authorization')).toBeUndefined()
  expect(editor.pendingCount).toBe(1)
  expect(editor.isDirty).toBe(true)
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  expect(api.deleteGlobalParam).not.toHaveBeenCalled()
  await input(host.querySelector('input[aria-label="搜索参数名称或说明"]'), '')
  expect(findRow('Authorization')).toBeUndefined()
  await input(findRow('Accept').querySelector('input[aria-label="参数说明"]'), '更新后的说明')
  expect(editor.pendingCount).toBe(2)
  expect(await editor.saveAll()).toBe(true)
  expect(api.deleteGlobalParam).toHaveBeenCalledExactlyOnceWith(12, 4)
  expect(api.updateGlobalParam).toHaveBeenCalledExactlyOnceWith(12, 3, {
    name: 'Accept', value: 'application/json', description: '更新后的说明',
  })
  expect(editor.pendingCount).toBe(0)
  expect(editor.isDirty).toBe(false)
})

it('retains a staged variable deletion when saving fails and retries only on the next save', async () => {
  await mount(GlobalVariablesPanel)
  api.deleteGlobalVariable.mockRejectedValueOnce(new Error('Save failed'))
  const deleteButton = findRow('base_url').querySelector('button[aria-label="删除变量"]')
  deleteButton.click()
  await settle()
  expect(findRow('base_url')).toBeTruthy()
  expect(editor.pendingCount).toBe(0)
  deleteButton.click()
  await settle()
  expect(findRow('base_url')).toBeUndefined()
  expect(api.deleteGlobalVariable).not.toHaveBeenCalled()
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(false)
  expect(editor.pendingCount).toBe(1)
  expect(editor.isDirty).toBe(true)
  expect(findRow('base_url')).toBeUndefined()
  expect(api.deleteGlobalVariable).toHaveBeenCalledExactlyOnceWith(12, 1)
  expect(await editor.saveAll()).toBe(true)
  expect(api.deleteGlobalVariable).toHaveBeenCalledTimes(2)
  expect(api.deleteGlobalVariable).toHaveBeenLastCalledWith(12, 1)
  expect(editor.pendingCount).toBe(0)
  expect(editor.isDirty).toBe(false)
})

it('drops an unsaved variable draft after two clicks without leaving a server deletion', async () => {
  api.getGlobalVariables.mockResolvedValue({ data: [] })
  await mount(GlobalVariablesPanel, 1)
  await input(findRow('').querySelector('input[aria-label="变量名"]'), 'local_draft')
  expect(editor.pendingCount).toBe(1)
  const deleteButton = findRow('local_draft').querySelector('button[aria-label="删除变量"]')
  deleteButton.click()
  await settle()
  expect(findRow('local_draft')).toBeTruthy()
  deleteButton.click()
  await settle()
  expect(findRow('local_draft')).toBeUndefined()
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(1)
  expect(editor.pendingCount).toBe(0)
  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalVariable).not.toHaveBeenCalled()
  expect(api.deleteGlobalVariable).not.toHaveBeenCalled()
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
})

it('keeps values as text when names change to password or token and saves their original contents', async () => {
  await mount(GlobalVariablesPanel)
  const nameField = findRow('base_url').querySelector('input[aria-label="变量名"]')
  const valueField = findRow('base_url').querySelector('input[aria-label="变量值"]')
  for (const [index, name] of ['password', 'access_token'].entries()) {
    await input(nameField, name)
    expect(findRow(name).querySelector('input[aria-label="变量值"]')).toBe(valueField)
    expect(valueField.type).toBe('text')
    expect(valueField.autocomplete).toBe('off')
    expect(valueField.value).toBe('https://example.test')
    expect(host.querySelector('.el-input__password, input[type="password"]')).toBeNull()
    expect(editor.pendingCount).toBe(1)
    expect(await editor.saveAll()).toBe(true)
    expect(api.updateGlobalVariable).toHaveBeenNthCalledWith(index + 1, 12, 1, { name, value: 'https://example.test' })
    expect(editor.pendingCount).toBe(0)
    expect(editor.isDirty).toBe(false)
    expect(valueField.type).toBe('text')
  }
})

it('edits and saves Authorization as ordinary text without password controls', async () => {
  await mount(GlobalParamsPanel)
  const valueField = findRow('Authorization').querySelector('input[aria-label="参数值"]')
  expect(valueField.type).toBe('text')
  expect(valueField.autocomplete).toBe('off')
  expect(valueField.value).toBe('Bearer {{token}}')
  await input(valueField, 'Bearer plain-token-value')
  expect(host.querySelector('.el-input__password, input[type="password"]')).toBeNull()
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateGlobalParam).toHaveBeenCalledExactlyOnceWith(12, 4, {
    name: 'Authorization', value: 'Bearer plain-token-value', description: '请求认证',
  })
  expect(editor.pendingCount).toBe(0)
  expect(editor.isDirty).toBe(false)
  expect(valueField.type).toBe('text')
  expect(valueField.value).toBe('Bearer plain-token-value')
})

it('adds consecutive variables through the trailing row without losing focus or saving the empty row', async () => {
  api.getGlobalVariables.mockResolvedValue({ data: [] })
  await mount(GlobalVariablesPanel, 1)
  expect([...host.querySelectorAll('button')].some(button => /新增|添加变量/.test(button.textContent))).toBe(false)
  expect(host.querySelector('.env-count').textContent).toBe('0')
  expect(findRow('').querySelector('button, .env-row-status')).toBeNull()
  expect(editor.pendingCount).toBe(0)
  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalVariable).not.toHaveBeenCalled()

  const firstName = findRow('').querySelector('input[placeholder="添加变量"]')
  firstName.focus()
  await input(firstName, 'f')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
  expect(findRow('f').querySelector('input[aria-label="变量名"]')).toBe(firstName)
  expect(document.activeElement).toBe(firstName)
  await input(firstName, 'first')
  await input(findRow('first').querySelector('input[aria-label="变量值"]'), 'one')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)

  const secondName = findRow('').querySelector('input[placeholder="添加变量"]')
  secondName.focus()
  await input(secondName, 'second')
  expect(document.activeElement).toBe(secondName)
  expect(findRow('second').querySelector('input[aria-label="变量名"]')).toBe(secondName)
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(3)
  expect(editor.pendingCount).toBe(2)
  expect(host.querySelector('.env-count').textContent).toBe('2')

  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalVariable).toHaveBeenCalledTimes(2)
  expect(api.createGlobalVariable).toHaveBeenNthCalledWith(1, 12, { name: 'first', value: 'one' })
  expect(api.createGlobalVariable).toHaveBeenNthCalledWith(2, 12, { name: 'second', value: '' })
  expect(editor.isDirty).toBe(false)
  expect(findRow('first').querySelector('input[aria-label="变量名"]')).toBe(firstName)
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(3)
})

it('keeps a value-first draft visible under a nonmatching search and appends a fresh blank row', async () => {
  await mount(GlobalVariablesPanel)
  await input(host.querySelector('input[aria-label="搜索变量名称"]'), 'not-matching-anything')
  const valueField = findRow('').querySelector('input[aria-label="变量值"]')
  valueField.focus()
  await input(valueField, 'new value')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
  expect(document.activeElement).toBe(valueField)
  expect(host.querySelectorAll('.el-table__row')[0].querySelector('input[aria-label="变量值"]')).toBe(valueField)
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(false)
  expect(api.createGlobalVariable).not.toHaveBeenCalled()

  await input(host.querySelectorAll('.el-table__row')[0].querySelector('input[aria-label="变量名"]'), 'new_key')
  expect(findRow('new_key')).toBeTruthy()
  expect(host.querySelector('input[aria-label="搜索变量名称"]').value).toBe('not-matching-anything')
  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalVariable).toHaveBeenCalledExactlyOnceWith(12, { name: 'new_key', value: 'new value' })
  await settle()
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(1)
  expect(findRow('')).toBeTruthy()
})

it('appends a blank Header when the description is entered first and saves only the completed draft', async () => {
  api.getGlobalParams.mockResolvedValue({ data: [] })
  await mount(GlobalParamsPanel, 1)
  expect([...host.querySelectorAll('button')].some(button => /新增|添加参数/.test(button.textContent))).toBe(false)
  const descriptionField = findRow('').querySelector('input[aria-label="参数说明"]')
  descriptionField.focus()
  await input(descriptionField, '业务标识')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
  expect(document.activeElement).toBe(descriptionField)
  expect(host.querySelectorAll('.el-table__row')[0].querySelector('input[aria-label="参数说明"]')).toBe(descriptionField)
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(false)
  expect(api.createGlobalParam).not.toHaveBeenCalled()

  await input(host.querySelectorAll('.el-table__row')[0].querySelector('input[placeholder="添加参数"]'), 'X-App')
  await input(findRow('X-App').querySelector('input[aria-label="参数值"]'), 'demo')
  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalParam).toHaveBeenCalledExactlyOnceWith(12, { name: 'X-App', value: 'demo', description: '业务标识' })
  expect(editor.pendingCount).toBe(0)
  expect(host.querySelector('.env-count').textContent).toBe('1')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
})

it('keeps the same focused input when a trailing draft is repeatedly filled and cleared', async () => {
  api.getGlobalVariables.mockResolvedValue({ data: [] })
  await mount(GlobalVariablesPanel, 1)
  const nameField = findRow('').querySelector('input[placeholder="添加变量"]')
  nameField.focus()
  for (let attempt = 0; attempt < 3; attempt++) {
    await input(nameField, `draft-${attempt}`)
    expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
    expect(document.activeElement).toBe(nameField)
    await input(nameField, '')
    expect(host.querySelectorAll('.el-table__row')).toHaveLength(1)
    expect(findRow('').querySelector('input[placeholder="添加变量"]')).toBe(nameField)
    expect(document.activeElement).toBe(nameField)
    expect(editor.isDirty).toBe(false)
  }
  expect(await editor.saveAll()).toBe(true)
  expect(api.createGlobalVariable).not.toHaveBeenCalled()
})

it('removes a cleared middle draft on blur while preserving stored empty records', async () => {
  api.getGlobalVariables.mockResolvedValue({ data: [{ id: 8, name: '', value: '' }] })
  await mount(GlobalVariablesPanel, 2)
  const storedEmptyRow = host.querySelectorAll('.el-table__row')[0]
  const middleName = host.querySelectorAll('.el-table__row')[1].querySelector('input[aria-label="变量名"]')
  middleName.focus()
  await input(middleName, 'middle-draft')
  const lastName = host.querySelectorAll('.el-table__row')[2].querySelector('input[aria-label="变量名"]')
  lastName.focus()
  await input(lastName, 'last-draft')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(4)

  middleName.focus()
  await input(middleName, '')
  expect(document.activeElement).toBe(middleName)
  expect(host.querySelectorAll('.el-table__row')[1].querySelector('input[aria-label="变量名"]')).toBe(middleName)
  middleName.blur()
  await settle()
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(3)
  expect(host.querySelectorAll('.el-table__row')[0]).toBe(storedEmptyRow)
  expect(storedEmptyRow.querySelector('button[aria-label="删除变量"]')).toBeTruthy()
  expect(host.querySelectorAll('.el-table__row')[1].querySelector('input[aria-label="变量名"]')).toBe(lastName)
  expect(host.querySelectorAll('.el-table__row')[2].querySelector('button')).toBeNull()
  expect(host.querySelector('.env-count').textContent).toBe('2')
  expect(editor.pendingCount).toBe(1)
})

it.each([
  ['global variables', GlobalVariablesPanel, 'base_url', '变量值', '删除变量', 'updateGlobalVariable', 1, { name: 'base_url', value: 'edited' }],
  ['global headers', GlobalParamsPanel, 'Accept', '参数值', '删除参数', 'updateGlobalParam', 3, { name: 'Accept', value: 'edited', description: '响应格式' }],
])('locks %s inputs from the parent while allowing the unified save to persist drafts', async (_, component, name, fieldLabel, deleteLabel, apiMethod, id, payload) => {
  const state = await mount(component)
  await input(findRow(name).querySelector(`input[aria-label="${fieldLabel}"]`), 'edited')
  const deleteButton = findRow(name).querySelector(`button[aria-label="${deleteLabel}"]`)
  deleteButton.click()
  await settle()
  expect(deleteButton.getAttribute('aria-pressed')).toBe('true')

  state.disabled = true
  await settle()
  const tableInputs = [...host.querySelectorAll('.el-table input')]
  expect(tableInputs.length).toBeGreaterThan(0)
  expect(tableInputs.every(field => field.disabled)).toBe(true)
  expect(deleteButton.disabled).toBe(true)
  expect(deleteButton.getAttribute('aria-pressed')).toBe('false')
  expect(editor.isSaving).toBe(false)
  expect(editor.validateAll()).toBe(true)
  expect(await editor.saveAll()).toBe(true)
  expect(api[apiMethod]).toHaveBeenCalledExactlyOnceWith(12, id, payload)
  expect(editor.pendingCount).toBe(0)
  expect(editor.isDirty).toBe(false)

  state.disabled = false
  await settle()
  expect(tableInputs.every(field => !field.disabled)).toBe(true)
  expect(deleteButton.disabled).toBe(false)
})

it.each([
  ['global variables', GlobalVariablesPanel, 'base_url', '变量名', '搜索变量名称', 'api_token'],
  ['global headers', GlobalParamsPanel, 'Accept', '参数名', '搜索参数名称或说明', 'Authorization'],
])('reveals invalid %s rows hidden by search when the parent prevalidates', async (_, component, name, nameLabel, searchLabel, keyword) => {
  await mount(component)
  const nameField = findRow(name).querySelector(`input[aria-label="${nameLabel}"]`)
  await input(nameField, '')
  await input(host.querySelector(`input[aria-label="${searchLabel}"]`), keyword)
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(2)
  expect(editor.validateAll()).toBe(false)
  await settle()
  expect(host.querySelector(`input[aria-label="${searchLabel}"]`).value).toBe('')
  expect(host.querySelectorAll('.el-table__row')).toHaveLength(3)
  expect([...host.querySelectorAll(`input[aria-label="${nameLabel}"]`)].some(field => field.value === '')).toBe(true)
  expect(editor.pendingCount).toBe(1)
  expect(api.createGlobalVariable).not.toHaveBeenCalled()
  expect(api.updateGlobalVariable).not.toHaveBeenCalled()
  expect(api.deleteGlobalVariable).not.toHaveBeenCalled()
  expect(api.createGlobalParam).not.toHaveBeenCalled()
  expect(api.updateGlobalParam).not.toHaveBeenCalled()
  expect(api.deleteGlobalParam).not.toHaveBeenCalled()
})
