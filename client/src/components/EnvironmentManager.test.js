// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import ElementPlus, { ElMessage, ElMessageBox } from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EnvironmentManager from './EnvironmentManager.vue'

const api = vi.hoisted(() => ({
  getEnvironments: vi.fn(), createEnvironment: vi.fn(), deleteEnvironment: vi.fn(),
}))
const panels = vi.hoisted(() => ({ instances: [], sequence: 0 }))
vi.mock('../api/envVariable', () => api)
vi.mock('./env/GlobalVariablesPanel.vue', () => makePanel('variables'))
vi.mock('./env/GlobalParamsPanel.vue', () => makePanel('params'))
vi.mock('./env/EnvironmentDetailPanel.vue', () => makePanel('environment'))

async function makePanel(kind) {
  const { computed, defineComponent, h, onUnmounted, reactive, toRefs } = await import('vue')
  return {
    default: defineComponent({
      props: ['projectId', 'envId', 'envName', 'disabled'],
      setup(props, { expose }) {
        const state = reactive({ pendingCount: 0, isSaving: false, isLoading: false })
        const instance = {
          kind, props, state, identity: ++panels.sequence, unmounted: false,
          validateAll: vi.fn(() => true),
          saveAll: vi.fn(async () => { state.pendingCount = 0; return true }),
        }
        panels.instances.push(instance)
        expose({ ...toRefs(state), isDirty: computed(() => state.pendingCount > 0), validateAll: instance.validateAll, saveAll: instance.saveAll })
        onUnmounted(() => { instance.unmounted = true })
        return () => h('div', { 'data-panel': kind, 'data-instance': instance.identity, 'data-env-id': props.envId }, props.envName || kind)
      },
    }),
  }
}

let app, host, state, onVisibility, onEnvironmentChanged
const settle = async () => { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }

beforeEach(() => {
  vi.clearAllMocks()
  panels.instances.length = 0
  panels.sequence = 0
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.spyOn(ElMessageBox, 'confirm').mockResolvedValue('confirm')
  vi.spyOn(ElMessage, 'success').mockImplementation(() => ({ close() {} }))
  vi.spyOn(ElMessage, 'info').mockImplementation(() => ({ close() {} }))
  api.getEnvironments.mockResolvedValue({ data: [
    { id: 1, name: '开发环境' }, { id: 2, name: '预发布环境' },
  ] })
  api.deleteEnvironment.mockResolvedValue({ data: {} })
  api.createEnvironment.mockResolvedValue({ data: { id: 3, name: '新环境' } })
})

afterEach(() => {
  app?.unmount()
  host?.remove()
  document.querySelectorAll('.el-overlay, .el-message, [id^="el-popper-container-"]').forEach(node => node.remove())
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function mount({ currentEnvId = '2', expectLoadFailure = false, expectLoadPending = false } = {}) {
  host = document.createElement('div')
  document.body.append(host)
  state = reactive({ visible: true, projectId: 12 })
  onVisibility = vi.fn(value => { state.visible = value })
  onEnvironmentChanged = vi.fn()
  app = createApp({ render: () => h(EnvironmentManager, {
    visible: state.visible, projectId: state.projectId, currentEnvId,
    'onUpdate:visible': onVisibility, 'onEnv-changed': onEnvironmentChanged,
  }) })
  app.use(ElementPlus)
  app.mount(host)
  await vi.waitFor(() => expect(document.querySelector('.env-manager-dialog')).toBeTruthy())
  await vi.waitFor(() => expect(api.getEnvironments).toHaveBeenCalledTimes(1))
  if (expectLoadFailure) {
    await vi.waitFor(() => expect(document.querySelector('.env-nav').textContent).toContain('环境加载失败'))
  } else if (!expectLoadPending) {
    await vi.waitFor(() => expect(document.querySelector('[data-panel="environment"]')).toBeTruthy())
  }
  await settle()
}

function activeEditor() {
  const visiblePanel = [...document.querySelectorAll('[data-panel]')].find(node => node.closest('.env-cached-panel').style.display !== 'none')
  return panels.instances.find(instance => instance.identity === Number(visiblePanel?.dataset.instance))
}
function footerButton(label) {
  return [...document.querySelectorAll('.env-footer-actions button')].find(button => button.textContent.trim() === label)
}
function navigation(label) {
  return [...document.querySelectorAll('.env-nav-item')].find(button => button.textContent.includes(label))
}
async function changePending(count = 1) { activeEditor().state.pendingCount = count; await settle() }
async function click(element) {
  expect(element).toBeTruthy()
  element.click()
  await settle()
}

it('matches environment IDs and keeps separate drafts when switching environments without saving or prompting', async () => {
  await mount()
  expect(activeEditor().props.envId).toBe(2)
  const initial = activeEditor()
  await changePending(2)
  await click(navigation('开发环境'))
  expect(activeEditor().props.envId).toBe(1)
  expect(initial.unmounted).toBe(false)
  const development = activeEditor()
  await changePending(1)
  await click(navigation('预发布环境'))
  expect(activeEditor().props.envId).toBe(2)
  expect(development.unmounted).toBe(false)
  expect(activeEditor()).toBe(initial)
  expect(activeEditor().state.pendingCount).toBe(2)
  expect(document.querySelector('.env-save-status').textContent).toContain('3 项修改待保存')
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  expect(initial.saveAll).not.toHaveBeenCalled()
  expect(development.saveAll).not.toHaveBeenCalled()
})

it('keeps failed saves open without claiming success or notifying environment changes', async () => {
  await mount()
  const editor = activeEditor()
  editor.saveAll.mockResolvedValue(false)
  await changePending()
  await click(footerButton('保存并关闭'))
  expect(editor.saveAll).toHaveBeenCalledTimes(1)
  expect(onVisibility).not.toHaveBeenCalled()
  expect(onEnvironmentChanged).not.toHaveBeenCalled()
  expect(ElMessage.success).not.toHaveBeenCalled()
  expect(document.querySelector('.env-save-status').textContent).toContain('1 项修改待保存')
})

it('saves changes and refreshes the parent while leaving the workspace open', async () => {
  await mount()
  const editor = activeEditor()
  await changePending(2)
  await click(footerButton('保存修改'))
  expect(editor.saveAll).toHaveBeenCalledTimes(1)
  expect(onEnvironmentChanged).toHaveBeenCalledTimes(1)
  expect(onVisibility).not.toHaveBeenCalled()
  expect(ElMessage.success).toHaveBeenCalledWith('修改已保存')
  expect(document.querySelector('.env-save-status').textContent).toContain('暂无未保存的修改')
})

it('only closes after a successful save with no newer edits left pending', async () => {
  await mount()
  const editor = activeEditor()
  await changePending()
  editor.saveAll.mockResolvedValueOnce(true)
  await click(footerButton('保存并关闭'))
  expect(editor.state.pendingCount).toBe(1)
  expect(onVisibility).not.toHaveBeenCalled()
  expect(ElMessage.success).not.toHaveBeenCalled()
  await click(footerButton('保存并关闭'))
  expect(onVisibility).toHaveBeenCalledWith(false)
  expect(state.visible).toBe(false)
  expect(editor.saveAll).toHaveBeenCalledTimes(2)
})

it('only prompts when closing, preserving all drafts on dismissal and discarding them together on confirmation', async () => {
  await mount()
  await changePending()
  const editor = activeEditor()
  await click(navigation('全局变量'))
  await changePending(2)
  const variables = activeEditor()
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  ElMessageBox.confirm.mockRejectedValueOnce('close')
  await click(document.querySelector('button[aria-label="关闭环境管理"]'))
  expect(activeEditor()).toBe(variables)
  expect(state.visible).toBe(true)
  expect(editor.state.pendingCount).toBe(1)
  expect(variables.state.pendingCount).toBe(2)
  expect(editor.saveAll).not.toHaveBeenCalled()
  ElMessageBox.confirm.mockRejectedValueOnce('cancel')
  await click(document.querySelector('button[aria-label="关闭环境管理"]'))
  expect(state.visible).toBe(false)
  expect(editor.unmounted).toBe(true)
  expect(variables.unmounted).toBe(true)
  expect(editor.saveAll).not.toHaveBeenCalled()
  expect(variables.saveAll).not.toHaveBeenCalled()
  state.visible = true
  await settle()
  await vi.waitFor(() => expect(activeEditor()).toBeTruthy())
  expect(activeEditor()).not.toBe(editor)
  expect(activeEditor().state.pendingCount).toBe(0)
})

it('saves all panels on close and keeps the failed panel open until a retry succeeds', async () => {
  await mount()
  await changePending()
  const editor = activeEditor()
  await click(navigation('全局参数'))
  await changePending(2)
  const params = activeEditor()
  params.saveAll.mockResolvedValueOnce(false)
  await click(navigation('全局变量'))
  await click(document.querySelector('button[aria-label="关闭环境管理"]'))
  expect(activeEditor()).toBe(params)
  expect(state.visible).toBe(true)
  expect(editor.state.pendingCount).toBe(0)
  expect(params.state.pendingCount).toBe(2)
  expect(editor.saveAll).toHaveBeenCalledTimes(1)
  await click(footerButton('保存并关闭'))
  expect(state.visible).toBe(false)
  expect(editor.saveAll).toHaveBeenCalledTimes(1)
  expect(params.saveAll).toHaveBeenCalledTimes(2)
  expect(onEnvironmentChanged).toHaveBeenCalledTimes(2)
})

it('shows a failed environment list and lets the user retry and select an environment', async () => {
  api.getEnvironments.mockRejectedValueOnce(new Error('load failed'))
  await mount({ expectLoadFailure: true })
  const retry = [...document.querySelectorAll('.env-nav-feedback button')].find(button => button.textContent.includes('重新加载'))
  await click(retry)
  expect(api.getEnvironments).toHaveBeenCalledTimes(2)
  expect(document.querySelector('.env-nav').textContent).not.toContain('环境加载失败')
  await click(navigation('预发布环境'))
  expect(activeEditor().props.envId).toBe(2)
})

it('waits for the initial environment list before mounting an editable panel', async () => {
  let resolveList
  api.getEnvironments.mockReturnValueOnce(new Promise(resolve => { resolveList = resolve }))
  await mount({ expectLoadPending: true })
  expect(document.querySelector('[data-panel]')).toBeNull()
  expect(document.querySelector('.env-initial-loading')).toBeTruthy()
  expect(navigation('全局参数').disabled).toBe(true)
  resolveList({ data: [{ id: 2, name: '预发布环境' }] })
  await vi.waitFor(() => expect(document.querySelector('[data-panel="environment"]')).toBeTruthy())
  expect(panels.instances.map(instance => instance.kind)).toEqual(['environment'])
  expect(activeEditor().props.envId).toBe(2)
})

it('preserves global parameter drafts when deleting the previously selected environment', async () => {
  await mount()
  const environment = activeEditor()
  await changePending(2)
  await click(navigation('全局参数'))
  await changePending()
  const parameters = activeEditor()
  await click(document.querySelector('button[aria-label="删除环境 预发布环境"]'))
  expect(api.deleteEnvironment).toHaveBeenCalledExactlyOnceWith(12, 2)
  expect(activeEditor()).toBe(parameters)
  expect(parameters.unmounted).toBe(false)
  expect(parameters.state.pendingCount).toBe(1)
  expect(parameters.saveAll).not.toHaveBeenCalled()
  expect(environment.unmounted).toBe(true)
  expect(environment.saveAll).not.toHaveBeenCalled()
  expect(document.querySelector('.env-save-status').textContent).toContain('1 项修改待保存')
  expect(navigation('预发布环境')).toBeUndefined()
})

it('aggregates global and environment drafts and saves them together from any active panel', async () => {
  await mount()
  await changePending(1)
  const environment = activeEditor()
  await click(navigation('全局变量'))
  await changePending(2)
  const variables = activeEditor()
  await click(navigation('全局参数'))
  await changePending(3)
  const params = activeEditor()
  await click(navigation('全局变量'))
  expect(activeEditor()).toBe(variables)
  expect(document.querySelector('.env-save-status').textContent).toContain('6 项修改待保存')
  expect(document.querySelectorAll('.env-nav-draft-dot')).toHaveLength(3)
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  for (const editor of [environment, variables, params]) expect(editor.saveAll).not.toHaveBeenCalled()
  await click(footerButton('保存修改'))
  for (const editor of [environment, variables, params]) {
    expect(editor.validateAll).toHaveBeenCalledTimes(1)
    expect(editor.saveAll).toHaveBeenCalledTimes(1)
    expect(editor.state.pendingCount).toBe(0)
  }
  expect(document.querySelectorAll('.env-nav-draft-dot')).toHaveLength(0)
  expect(activeEditor()).toBe(variables)
  expect(onEnvironmentChanged).toHaveBeenCalledTimes(1)
  expect(onVisibility).not.toHaveBeenCalled()
})

it('validates every dirty panel before any write and reveals a hidden invalid draft', async () => {
  await mount()
  await changePending(1)
  const environment = activeEditor()
  await click(navigation('全局变量'))
  await changePending(1)
  const variables = activeEditor()
  variables.validateAll.mockReturnValue(false)
  await click(navigation('全局参数'))
  await changePending(1)
  const params = activeEditor()
  await click(footerButton('保存修改'))
  expect(activeEditor()).toBe(variables)
  for (const editor of [environment, variables, params]) expect(editor.saveAll).not.toHaveBeenCalled()
  expect(document.querySelector('.env-save-status').textContent).toContain('3 项修改待保存')
  expect(onEnvironmentChanged).not.toHaveBeenCalled()
  expect(ElMessage.success).not.toHaveBeenCalled()
})

it('locks all cached editors and navigation during a workspace save', async () => {
  await mount()
  await changePending()
  const environment = activeEditor()
  let finishSave
  environment.saveAll.mockImplementationOnce(() => new Promise(resolve => {
    finishSave = () => { environment.state.pendingCount = 0; resolve(true) }
  }))
  await click(navigation('全局变量'))
  await changePending()
  const variables = activeEditor()
  await click(footerButton('保存修改'))
  expect(environment.props.disabled).toBe(true)
  expect(variables.props.disabled).toBe(true)
  expect(navigation('全局参数').disabled).toBe(true)
  expect(footerButton('保存并关闭').disabled).toBe(true)
  expect(footerButton('保存修改').disabled).toBe(false)
  await click(footerButton('保存修改'))
  expect(environment.saveAll).toHaveBeenCalledTimes(1)
  expect(variables.saveAll).not.toHaveBeenCalled()
  expect(ElMessage.info).toHaveBeenCalledWith('正在保存，请稍候')
  finishSave()
  await settle()
  expect(environment.props.disabled).toBe(false)
  expect(variables.props.disabled).toBe(false)
  expect(variables.saveAll).toHaveBeenCalledTimes(1)
})

it('starts a fresh workspace when the project changes', async () => {
  await mount()
  await changePending()
  const environment = activeEditor()
  await click(navigation('全局变量'))
  await changePending()
  const variables = activeEditor()
  state.projectId = 99
  await settle()
  await vi.waitFor(() => expect(activeEditor()?.props.projectId).toBe(99))
  expect(environment.unmounted).toBe(true)
  expect(variables.unmounted).toBe(true)
  expect(activeEditor().state.pendingCount).toBe(0)
  expect(environment.saveAll).not.toHaveBeenCalled()
  expect(variables.saveAll).not.toHaveBeenCalled()
})

it('can create an environment without saving or dropping drafts in other panels', async () => {
  await mount()
  await changePending(2)
  const environment = activeEditor()
  vi.spyOn(ElMessageBox, 'prompt').mockResolvedValue({ value: '新环境' })
  api.getEnvironments.mockResolvedValueOnce({ data: [
    { id: 1, name: '开发环境' }, { id: 2, name: '预发布环境' }, { id: 3, name: '新环境' },
  ] })
  await click([...document.querySelectorAll('button')].find(button => button.textContent.trim() === '新建环境'))
  expect(activeEditor().props.envId).toBe(3)
  expect(environment.unmounted).toBe(false)
  expect(environment.state.pendingCount).toBe(2)
  expect(environment.saveAll).not.toHaveBeenCalled()
  expect(ElMessageBox.confirm).not.toHaveBeenCalled()
  await click(navigation('预发布环境'))
  expect(activeEditor()).toBe(environment)
})

it.each([true, false])('ignores a late save result (%s) after a new workspace opens', async saved => {
  await mount()
  await changePending()
  const oldEditor = activeEditor()
  let resolveSave
  oldEditor.saveAll.mockReturnValueOnce(new Promise(resolve => { resolveSave = resolve }))
  await click(footerButton('保存并关闭'))
  state.visible = false
  await settle()
  state.projectId = 99
  api.getEnvironments.mockResolvedValueOnce({ data: [{ id: 99, name: '新项目环境' }] })
  state.visible = true
  await settle()
  await vi.waitFor(() => expect(activeEditor()?.props.envId).toBe(99))
  const freshEditor = activeEditor()
  oldEditor.state.pendingCount = saved ? 0 : 1
  resolveSave(saved)
  await settle()
  expect(state.visible).toBe(true)
  expect(activeEditor()).toBe(freshEditor)
  expect(panels.instances.filter(instance => !instance.unmounted)).toEqual([freshEditor])
  expect(onVisibility).not.toHaveBeenCalled()
  expect(onEnvironmentChanged).not.toHaveBeenCalled()
  expect(ElMessage.success).not.toHaveBeenCalled()
})
