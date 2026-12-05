// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EnvironmentDetailPanel from './EnvironmentDetailPanel.vue'
import * as api from '../../api/envVariable'

vi.mock('../../api/envVariable', () => ({
  getPrefixUrls: vi.fn(), createPrefixUrl: vi.fn(), updatePrefixUrl: vi.fn(), deletePrefixUrl: vi.fn(),
  getEnvVariablesByEnv: vi.fn(), createEnvVariableByEnv: vi.fn(), updateEnvVariableByEnv: vi.fn(), deleteEnvVariableByEnv: vi.fn(),
  updateEnvironment: vi.fn()
}))

let app, host, editor
const settle = async () => { await Promise.resolve(); await nextTick(); await Promise.resolve(); await nextTick() }
beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.spyOn(ElMessage, 'success').mockImplementation(() => {})
  vi.spyOn(ElMessage, 'warning').mockImplementation(() => {})
  vi.spyOn(ElMessage, 'error').mockImplementation(() => {})
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm')
  api.getPrefixUrls.mockResolvedValue({ data: [{ id: 1, module: '核心模块', service: 'api', url: 'https://api.example.com' }] })
  api.getEnvVariablesByEnv.mockResolvedValue({ data: [
    { id: 1, name: 'access_token', value: 'example-secret' },
    { id: 2, name: 'region', value: 'east' },
    { id: 3, name: 'timeout', value: '30' }
  ] })
  api.updatePrefixUrl.mockResolvedValue({ data: {} })
  api.createPrefixUrl.mockResolvedValue({ data: { id: 2 } })
  api.updateEnvVariableByEnv.mockResolvedValue({ data: {} })
  api.createEnvVariableByEnv.mockResolvedValue({ data: { id: 4 } })
  api.deletePrefixUrl.mockResolvedValue({})
  api.deleteEnvVariableByEnv.mockResolvedValue({})
  api.updateEnvironment.mockResolvedValue({ data: {} })
})
afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('.el-overlay, [id^="el-popper-container-"]').forEach(node => node.remove())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
async function mount() {
  const state = reactive({ name: '开发环境', disabled: false, visible: true })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(EnvironmentDetailPanel, {
    projectId: 7, envId: 11, envName: state.name, ref: instance => { editor = instance },
    disabled: state.disabled, style: { display: state.visible ? '' : 'none' },
    onEnvRenamed: (_, name) => { state.name = name }
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  return state
}
function inputFor(label) { return host.querySelector(`input[aria-label="${label}"]`) }
function variableRow(name) {
  return [...host.querySelectorAll('.el-table__row')].find(row => row.querySelector('input[aria-label="环境变量名"]')?.value === name)
}
function variableRows() { return [...host.querySelectorAll('.el-table__row')].filter(row => row.querySelector('input[aria-label="环境变量名"]')) }
function prefixRows() { return [...host.querySelectorAll('.el-table__row')].filter(row => row.querySelector('input[aria-label="前置 URL"]')) }
function blankVariableRow() {
  return variableRows().find(row => row.querySelector('input[aria-label="环境变量名"]').value === '' && row.querySelector('input[aria-label="环境变量值"]').value === '')
}
async function input(element, value) {
  expect(element).toBeTruthy()
  element.value = value
  element.dispatchEvent(new Event('input', { bubbles: true }))
  await settle()
}

it('renders variable values as plain text and limits searches to names', async () => {
  await mount()
  const secretField = variableRow('access_token').querySelector('input[aria-label="环境变量值"]')
  expect(secretField.type).toBe('text')
  expect(secretField.value).toBe('example-secret')
  expect(host.querySelector('input[type="password"], .el-input__password')).toBeNull()
  expect(variableRow('region').querySelector('input[aria-label="环境变量值"]').type).toBe('text')
  await input(inputFor('搜索环境变量'), 'example-secret')
  expect(variableRows()).toHaveLength(1)
  expect(blankVariableRow()).toBeDefined()
  expect(variableRow('access_token')).toBeUndefined()
  await input(inputFor('搜索环境变量'), 'token')
  expect(variableRow('access_token')).toBeDefined()
  expect(variableRow('region')).toBeUndefined()
})

it('does not turn a password-named draft into a credential field and saves its original value', async () => {
  await mount()
  const draft = blankVariableRow()
  const nameField = draft.querySelector('input[aria-label="环境变量名"]')
  const valueField = draft.querySelector('input[aria-label="环境变量值"]')
  await input(valueField, 'example-config-value')
  for (const name of ['setting', 'password', 'access_token', 'password']) {
    await input(nameField, name)
    expect(draft.querySelector('input[aria-label="环境变量值"]')).toBe(valueField)
    expect(valueField.type).toBe('text')
    expect(valueField.autocomplete).toBe('off')
    expect(valueField.value).toBe('example-config-value')
    expect(host.querySelector('input[type="password"], .el-input__password')).toBeNull()
  }
  expect(await editor.saveAll()).toBe(true)
  expect(api.createEnvVariableByEnv).toHaveBeenCalledExactlyOnceWith(7, 11, {
    name: 'password', value: 'example-config-value',
  })
  expect(editor.isDirty).toBe(false)
  expect(valueField.type).toBe('text')
})

it('stages only the twice-confirmed filtered variable and deletes it on footer save', async () => {
  await mount()
  await input(inputFor('搜索环境变量'), 'timeout')
  const button = variableRow('timeout').querySelector('button[aria-label="删除环境变量"]')
  button.click()
  await settle()
  expect(button.getAttribute('aria-pressed')).toBe('true')
  expect(variableRow('timeout')).toBeDefined()
  expect(editor.isDirty).toBe(false)
  expect(api.deleteEnvVariableByEnv).not.toHaveBeenCalled()
  button.click()
  await settle()
  expect(editor.pendingCount).toBe(1)
  expect(api.deleteEnvVariableByEnv).not.toHaveBeenCalled()
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  await input(inputFor('搜索环境变量'), '')
  expect(variableRow('timeout')).toBeUndefined()
  expect(variableRow('access_token')).toBeDefined()
  expect(variableRow('region')).toBeDefined()
  expect(blankVariableRow()).toBe(variableRows().at(-1))
  expect(await editor.saveAll()).toBe(true)
  expect(api.deleteEnvVariableByEnv).toHaveBeenCalledExactlyOnceWith(7, 11, 3)
  expect(editor.isDirty).toBe(false)
})

it('resets URL delete confirmation after four seconds and never writes before saving', async () => {
  vi.useFakeTimers()
  await mount()
  expect(host.querySelector('button[aria-label="保存前置 URL"], button[aria-label="保存环境变量"]')).toBeNull()
  const button = prefixRows()[0].querySelector('button[aria-label="删除前置 URL"]')
  button.click()
  await settle()
  expect(button.classList.contains('is-armed')).toBe(true)
  await vi.advanceTimersByTimeAsync(4001)
  expect(button.getAttribute('aria-pressed')).toBe('false')
  expect(button.classList.contains('is-armed')).toBe(false)
  button.click()
  await settle()
  expect(prefixRows()).toHaveLength(2)
  expect(editor.pendingCount).toBe(0)
  button.click()
  await settle()
  expect(prefixRows()).toHaveLength(1)
  expect(editor.pendingCount).toBe(1)
  expect(api.deletePrefixUrl).not.toHaveBeenCalled()
  expect(await editor.saveAll()).toBe(true)
  expect(api.deletePrefixUrl).toHaveBeenCalledExactlyOnceWith(7, 11, 1)
  expect(editor.isDirty).toBe(false)
})

it('saves edits from both sections even when the edited row is hidden by search', async () => {
  await mount()
  await input(inputFor('前置 URL'), 'https://staging.example.com')
  await input(variableRow('region').querySelector('input[aria-label="环境变量值"]'), 'west')
  await input(inputFor('搜索环境变量'), 'timeout')
  expect(editor.pendingCount).toBe(2)
  expect(await editor.saveAll()).toBe(true)
  expect(api.updatePrefixUrl).toHaveBeenCalledExactlyOnceWith(7, 11, 1, { module: '核心模块', service: 'api', url: 'https://staging.example.com' })
  expect(api.updateEnvVariableByEnv).toHaveBeenCalledExactlyOnceWith(7, 11, 2, { name: 'region', value: 'west' })
  expect(editor.isDirty).toBe(false)
})

it('validates value-first drafts before writing another section and reveals the incomplete name', async () => {
  await mount()
  await input(inputFor('前置 URL'), 'https://staging.example.com')
  await input(inputFor('搜索环境变量'), 'region')
  await input(blankVariableRow().querySelector('input[aria-label="环境变量值"]'), 'draft value')
  expect(inputFor('搜索环境变量').value).toBe('region')
  expect(editor.pendingCount).toBe(2)
  expect(await editor.saveAll()).toBe(false)
  expect(api.updatePrefixUrl).not.toHaveBeenCalled()
  expect(api.createEnvVariableByEnv).not.toHaveBeenCalled()
  expect(ElMessage.warning).toHaveBeenCalledWith('变量名不能为空')
  expect(inputFor('搜索环境变量').value).toBe('')
})

it('keeps blank entry rows without action buttons, dirty counts, or save requests', async () => {
  api.getPrefixUrls.mockResolvedValueOnce({ data: [] })
  api.getEnvVariablesByEnv.mockResolvedValueOnce({ data: [] })
  await mount()
  expect(prefixRows()).toHaveLength(1)
  expect(variableRows()).toHaveLength(1)
  expect(inputFor('前置 URL').placeholder).toBe('添加前置 URL')
  expect(inputFor('环境变量名').placeholder).toBe('添加变量')
  expect([...host.querySelectorAll('.env-count')].map(node => node.textContent)).toEqual(['0', '0'])
  expect(host.querySelector('.env-heading-meta').textContent).toContain('0 个服务地址0 个变量')
  expect(host.querySelectorAll('.env-row-actions button')).toHaveLength(0)
  expect([...host.querySelectorAll('button')].some(button => /添加服务|添加变量/.test(button.textContent))).toBe(false)
  expect(editor.pendingCount).toBe(0)
  expect(editor.isDirty).toBe(false)
  expect(await editor.saveAll()).toBe(true)
  expect(api.createPrefixUrl).not.toHaveBeenCalled()
  expect(api.createEnvVariableByEnv).not.toHaveBeenCalled()
  expect(api.updatePrefixUrl).not.toHaveBeenCalled()
  expect(api.updateEnvVariableByEnv).not.toHaveBeenCalled()
})

it('appends a new entry row while typing URLs and consecutive variables', async () => {
  await mount()
  await input(prefixRows().at(-1).querySelector('input[aria-label="前置 URL"]'), 'https://staging.example.com')
  expect(prefixRows()).toHaveLength(3)
  expect(prefixRows().at(-1).querySelector('input[aria-label="前置 URL"]').value).toBe('')

  await input(blankVariableRow().querySelector('input[aria-label="环境变量名"]'), 'first')
  expect(variableRows()).toHaveLength(5)
  await input(variableRow('first').querySelector('input[aria-label="环境变量值"]'), 'one')
  expect(variableRows()).toHaveLength(5)
  await input(blankVariableRow().querySelector('input[aria-label="环境变量名"]'), 'second')
  expect(variableRows()).toHaveLength(6)
  expect(blankVariableRow()).toBe(variableRows().at(-1))
  expect([...host.querySelectorAll('.env-count')].map(node => node.textContent)).toEqual(['2', '5'])
  expect(editor.pendingCount).toBe(3)
  expect(await editor.saveAll()).toBe(true)
  expect(api.createPrefixUrl).toHaveBeenCalledExactlyOnceWith(7, 11, { module: '默认模块', service: '默认服务', url: 'https://staging.example.com' })
  expect(api.createEnvVariableByEnv).toHaveBeenCalledTimes(2)
  expect(api.createEnvVariableByEnv).toHaveBeenNthCalledWith(1, 7, 11, { name: 'first', value: 'one' })
  expect(api.createEnvVariableByEnv).toHaveBeenNthCalledWith(2, 7, 11, { name: 'second', value: '' })
  expect(editor.isDirty).toBe(false)
  expect(blankVariableRow().querySelectorAll('button')).toHaveLength(0)
})

it('keeps unmatched drafts visible while searching, including when their value is entered first', async () => {
  await mount()
  await input(inputFor('搜索环境变量'), 'region')
  const draft = blankVariableRow()
  await input(draft.querySelector('input[aria-label="环境变量值"]'), 'west')
  expect(variableRows()).toHaveLength(3)
  expect(blankVariableRow()).toBe(variableRows().at(-1))
  const nameInput = draft.querySelector('input[aria-label="环境变量名"]')
  await input(nameInput, 'new')
  expect(variableRow('new')).toBe(draft)
  await input(nameInput, 'new_setting')
  expect(variableRow('new_setting')).toBe(draft)
  expect(inputFor('搜索环境变量').value).toBe('region')
  expect(variableRow('new_setting').querySelector('input[aria-label="环境变量值"]').value).toBe('west')
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(true)
  expect(api.createEnvVariableByEnv).toHaveBeenCalledExactlyOnceWith(7, 11, { name: 'new_setting', value: 'west' })
  expect(variableRow('region')).toBeDefined()
  expect(variableRow('new_setting')).toBeUndefined()
  expect(blankVariableRow()).toBe(variableRows().at(-1))
})

it('does not accumulate blank rows when trailing inputs are repeatedly filled and cleared', async () => {
  await mount()
  const nameInput = blankVariableRow().querySelector('input[aria-label="环境变量名"]')
  const urlInput = prefixRows().at(-1).querySelector('input[aria-label="前置 URL"]')
  for (let index = 0; index < 3; index += 1) {
    await input(nameInput, `draft_${index}`)
    expect(variableRows()).toHaveLength(5)
    await input(nameInput, '')
    expect(variableRows()).toHaveLength(4)
    expect(blankVariableRow().querySelector('input[aria-label="环境变量名"]')).toBe(nameInput)
    await input(urlInput, `https://example.com/${index}`)
    expect(prefixRows()).toHaveLength(3)
    await input(urlInput, '')
    expect(prefixRows()).toHaveLength(2)
    expect(prefixRows().at(-1).querySelector('input[aria-label="前置 URL"]')).toBe(urlInput)
  }
  expect(editor.pendingCount).toBe(0)
  expect([...host.querySelectorAll('.env-count')].map(node => node.textContent)).toEqual(['1', '3'])
})

it('keeps a cleared middle draft in place during typing and removes the extra blank on blur', async () => {
  await mount()
  await input(blankVariableRow().querySelector('input[aria-label="环境变量名"]'), 'first')
  await input(blankVariableRow().querySelector('input[aria-label="环境变量名"]'), 'second')
  const first = variableRow('first')
  const second = variableRow('second')
  const firstInput = first.querySelector('input[aria-label="环境变量名"]')
  await input(firstInput, '')
  expect(variableRows().indexOf(first)).toBeLessThan(variableRows().indexOf(second))
  expect(first.isConnected).toBe(true)
  expect(variableRows()).toHaveLength(6)
  firstInput.dispatchEvent(new FocusEvent('blur', { bubbles: true }))
  await settle()
  expect(first.isConnected).toBe(false)
  expect(variableRow('second')).toBe(second)
  expect(variableRows()).toHaveLength(5)
  expect(blankVariableRow()).toBe(variableRows().at(-1))
  expect(editor.pendingCount).toBe(1)
})

it('shows a retry action instead of an empty collection when loading fails', async () => {
  api.getPrefixUrls.mockRejectedValueOnce(new Error('request failed'))
  await mount()
  expect(host.querySelector('[role="alert"]').textContent).toContain('前置 URL 加载失败')
  expect(host.textContent).not.toContain('添加第一个服务地址')
  host.querySelector('[role="alert"] button').click()
  await settle()
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(inputFor('前置 URL').value).toBe('https://api.example.com')
})

it('keeps Enter and blur name changes local and writes the name only on footer save', async () => {
  const state = await mount()
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), '预发布环境')
  expect(editor.isDirty).toBe(true)
  const nameField = inputFor('环境名称')
  nameField.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', bubbles: true }))
  nameField.dispatchEvent(new FocusEvent('blur', { bubbles: true }))
  await settle()
  expect(api.updateEnvironment).not.toHaveBeenCalled()
  expect(host.querySelector('.env-heading-title').textContent).toBe('预发布环境')
  expect(state.name).toBe('开发环境')
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateEnvironment).toHaveBeenCalledExactlyOnceWith(7, 11, { name: '预发布环境' })
  expect(state.name).toBe('预发布环境')
  expect(editor.isDirty).toBe(false)
})

it('preserves a failed name draft and lets Escape undo only the current input', async () => {
  const state = await mount()
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), '尚未保存')
  api.updateEnvironment.mockRejectedValueOnce(new Error('request failed'))
  expect(await editor.saveAll()).toBe(false)
  expect(host.querySelector('.env-heading-title').textContent).toBe('尚未保存')
  expect(editor.isDirty).toBe(true)
  expect(state.name).toBe('开发环境')
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  expect(inputFor('环境名称').value).toBe('尚未保存')
  await input(inputFor('环境名称'), '撤销本次输入')
  inputFor('环境名称').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await settle()
  expect(host.querySelector('.env-heading-title').textContent).toBe('尚未保存')
  expect(editor.pendingCount).toBe(1)
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateEnvironment).toHaveBeenLastCalledWith(7, 11, { name: '尚未保存' })
  expect(state.name).toBe('尚未保存')
  expect(editor.isDirty).toBe(false)
})

it('does not rename when another section fails to save and retains both drafts for retry', async () => {
  const state = await mount()
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), '预发布环境')
  inputFor('环境名称').dispatchEvent(new FocusEvent('blur', { bubbles: true }))
  await input(inputFor('前置 URL'), 'https://staging.example.com')
  api.updatePrefixUrl.mockRejectedValueOnce(new Error('request failed'))
  expect(await editor.saveAll()).toBe(false)
  expect(api.updateEnvironment).not.toHaveBeenCalled()
  expect(editor.pendingCount).toBe(2)
  expect(state.name).toBe('开发环境')
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateEnvironment).toHaveBeenCalledExactlyOnceWith(7, 11, { name: '预发布环境' })
  expect(editor.isDirty).toBe(false)
})

it('validates an empty local name before writing any row updates', async () => {
  await mount()
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), ' ')
  inputFor('环境名称').dispatchEvent(new FocusEvent('blur', { bubbles: true }))
  await input(inputFor('前置 URL'), 'https://staging.example.com')
  expect(await editor.saveAll()).toBe(false)
  expect(ElMessage.warning).toHaveBeenCalledWith('环境名称不能为空')
  expect(api.updateEnvironment).not.toHaveBeenCalled()
  expect(api.updatePrefixUrl).not.toHaveBeenCalled()
  expect(editor.pendingCount).toBe(2)
})

it('exposes synchronous preflight validation without submitting any drafts', async () => {
  await mount()
  const draft = blankVariableRow()
  await input(draft.querySelector('input[aria-label="环境变量值"]'), 'draft value')
  expect(editor.validateAll()).toBe(false)
  expect(ElMessage.warning).toHaveBeenCalledWith('变量名不能为空')
  expect(api.createEnvVariableByEnv).not.toHaveBeenCalled()
  expect(api.updateEnvironment).not.toHaveBeenCalled()
  expect(editor.pendingCount).toBe(1)
  await input(draft.querySelector('input[aria-label="环境变量名"]'), 'setting')
  expect(editor.validateAll()).toBe(true)
  expect(api.createEnvVariableByEnv).not.toHaveBeenCalled()
  expect(editor.pendingCount).toBe(1)
})

it('locks all editing for a parent batch while allowing programmatic validation and saving', async () => {
  const state = await mount()
  await input(variableRow('region').querySelector('input[aria-label="环境变量值"]'), 'west')
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), '预发布环境')
  state.disabled = true
  await settle()
  expect(inputFor('环境名称').disabled).toBe(true)
  expect([...host.querySelectorAll('.env-data-table input, .env-row-delete-toggle')].every(control => control.disabled)).toBe(true)
  expect(editor.isSaving).toBe(false)
  expect(editor.validateAll()).toBe(true)
  expect(await editor.saveAll()).toBe(true)
  expect(api.updateEnvVariableByEnv).toHaveBeenCalledExactlyOnceWith(7, 11, 2, { name: 'region', value: 'west' })
  expect(api.updateEnvironment).toHaveBeenCalledExactlyOnceWith(7, 11, { name: '预发布环境' })
  expect(host.querySelector('button[aria-label="重命名环境"]').disabled).toBe(true)
  expect(editor.isDirty).toBe(false)
  state.disabled = false
  await settle()
  expect(host.querySelector('button[aria-label="重命名环境"]').disabled).toBe(false)
})

it('retains the same name and row drafts while its cached panel is hidden and shown', async () => {
  const state = await mount()
  host.querySelector('button[aria-label="重命名环境"]').click()
  await settle()
  await input(inputFor('环境名称'), '未保存的名称')
  inputFor('环境名称').dispatchEvent(new FocusEvent('blur', { bubbles: true }))
  const draft = blankVariableRow()
  await input(draft.querySelector('input[aria-label="环境变量值"]'), '未完成的变量')
  state.visible = false
  await settle()
  expect(editor.validateAll()).toBe(false)
  expect(api.updateEnvironment).not.toHaveBeenCalled()
  expect(api.createEnvVariableByEnv).not.toHaveBeenCalled()
  state.visible = true
  await settle()
  expect(host.querySelector('.env-heading-title').textContent).toBe('未保存的名称')
  expect(draft.isConnected).toBe(true)
  expect(draft.querySelector('input[aria-label="环境变量值"]').value).toBe('未完成的变量')
  expect(editor.pendingCount).toBe(2)
  expect(api.getPrefixUrls).toHaveBeenCalledTimes(1)
  expect(api.getEnvVariablesByEnv).toHaveBeenCalledTimes(1)
})

it('assigns distinct accessible section headings to cached environment instances', async () => {
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h('div', [11, 12].map(envId => h(EnvironmentDetailPanel, {
    projectId: 7, envId, envName: `环境 ${envId}`
  }))) })
  app.use(ElementPlus)
  app.mount(host)
  await settle()
  const sections = [...host.querySelectorAll('section.env-config-section')]
  const headingIds = sections.map(section => section.getAttribute('aria-labelledby'))
  expect(headingIds).toHaveLength(4)
  expect(new Set(headingIds).size).toBe(4)
  sections.forEach(section => {
    expect(section.querySelector('h4').id).toBe(section.getAttribute('aria-labelledby'))
  })
})
