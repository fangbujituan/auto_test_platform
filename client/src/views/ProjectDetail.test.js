// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: Object.fromEntries(['getApis', 'createApi', 'updateApi', 'deleteApi', 'getApiCategories', 'testApi',
    'getApiCase', 'createApiCase', 'updateApiCase', 'deleteApiCase', 'testApiCase'].map(key => [key, vi.fn()])),
  folders: Object.fromEntries(['getFolderTree', 'createFolder', 'updateFolder', 'deleteFolder', 'initProjectFolders'].map(key => [key, vi.fn()])),
  message: { info: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn() },
  confirm: vi.fn(), setCurrentKey: vi.fn(), expand: vi.fn(), resetEditors: vi.fn(),
}))
vi.mock('../api/api', () => mocks.api)
vi.mock('../api/folder', () => mocks.folders)
vi.mock('../api/envVariable', () => ({ getEnvironments: async () => ({ data: [] }), getPrefixUrls: async () => ({ data: [] }) }))
vi.mock('element-plus', () => ({ ElMessage: mocks.message, ElMessageBox: { confirm: mocks.confirm } }))
vi.mock('../components/MainLayout.vue', async () => {
  const { h } = await import('vue')
  return { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } }
})
vi.mock('../components/ProjectSidebar.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/ImportApiDialog.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/BatchImportDialog.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/EnvVariablePanel.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/EnvironmentManager.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/ApiTabs.vue', async () => {
  const { h } = await import('vue')
  return { default: { props: ['tabs'], emits: ['select'], setup: (props, { emit }) => () => h('nav',
    props.tabs.map(tab => h('button', { 'data-tab': `${tab.type}_${tab.rawId}`, onClick: () => emit('select', tab.id) }, tab.name))) } }
})
vi.mock('../components/ApiDetailPanel.vue', async () => {
  const { h } = await import('vue')
  return { default: {
    props: ['editableApi', 'isCase', 'caseBreadcrumbs'], emits: ['save-as-case', 'send'],
    setup(props, { emit, expose }) {
      expose({ resetEditors: mocks.resetEditors })
      return () => h('section', { 'data-is-case': String(props.isCase) }, [
        props.isCase
          ? h('nav', { 'data-case-breadcrumb': '' }, [...(props.caseBreadcrumbs || []).map(crumb => crumb.name), props.editableApi.name].join(' > '))
          : h('button', { 'data-save-as-case': '', onClick: () => emit('save-as-case') }, '保存为用例'),
        h('button', { 'data-send': '', onClick: () => emit('send') }, '发送'),
      ])
    },
  } }
})

import ProjectDetail from './ProjectDetail.vue'

const apps = []
const Empty = defineComponent({ render: () => null })
const Slot = defineComponent({ setup: (_, { slots }) => () => h('div', slots.default?.()) })
const Button = defineComponent({ setup: (_, { slots }) => () => h('button', slots.default?.()) })
const Dialog = defineComponent({ props: ['modelValue', 'title'], setup: (props, { slots }) => () =>
  props.modelValue ? h('section', { 'data-dialog': props.title }, [slots.default?.(), slots.footer?.()]) : null })
const Tree = defineComponent({
  props: ['data'], emits: ['node-click'],
  setup(props, { emit, expose }) {
    expose({ setCurrentKey: mocks.setCurrentKey, getNode: key => ({ expand: () => mocks.expand(key),
      parent: { expand: () => mocks.expand('parent'), parent: null } }) })
    const renderNode = data => h('div', [
      h('button', { 'data-node': `${data.type}_${data.raw_id}`, onClick: () => emit('node-click', data) }, data.name),
      ...(data.children || []).map(renderNode),
    ])
    return () => h('div', props.data.map(renderNode))
  },
})

const sourceApi = () => ({ type: 'api', raw_id: 1, id: 'api_1', name: '查询用户', method: 'POST',
  base_url: 'https://example.test', path: '/users', headers: {}, params: {}, body: { id: 1 },
  body_type: 'json', assertions: [{ type: 'status_code', expected: 200 }], response_example: null,
  folder_id: 1, children: [] })
const savedCase = (id = 1, request = {}) => ({ type: 'api_case', id: `api_case_${id}`, raw_id: id,
  api_id: 1, project_id: 1, name: '用户用例', description: '', folder_id: 1, status: 1,
  request: { method: 'POST', path: '/users', base_url: 'https://example.test', headers: {}, params: {}, body: false, body_type: 'json', prefix_url_id: null, ...request },
  response_snapshot: null })
let tree
const resetTree = () => { tree = [{ type: 'folder', raw_id: 1, id: 'folder_1', name: '模块', children: [sourceApi()] }] }
async function settle() { for (let count = 0; count < 12; count++) { await Promise.resolve(); await nextTick() } }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
async function mountPage() {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:projectId', component: ProjectDetail }] })
  await router.push('/projects/1')
  const app = createApp({ render: () => h(RouterView) })
  app.config.warnHandler = () => {}
  app.directive('loading', () => {})
  for (const name of ['ElIcon', 'ElTag', 'ElDropdown', 'ElForm', 'ElFormItem', 'ElDescriptions', 'ElDescriptionsItem', 'ElText', 'ElAlert']) app.component(name, Slot)
  for (const name of ['ElEmpty', 'ElDropdownMenu', 'ElTreeSelect']) app.component(name, Empty)
  app.component('ElDialog', Dialog)
  app.component('ElTree', Tree)
  app.component('ElButton', Button)
  app.component('ElInput', defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], setup: (props, { emit }) => () =>
    h('input', { value: props.modelValue, onInput: event => emit('update:modelValue', event.target.value) }) }))
  app.component('ElCheckbox', defineComponent({ props: ['modelValue'], emits: ['update:modelValue'], setup: (props, { emit, slots }) => () =>
    h('label', [h('input', { type: 'checkbox', checked: props.modelValue, onChange: event => emit('update:modelValue', event.target.checked) }), slots.default?.()]) }))
  app.use(router)
  const container = document.createElement('div'); document.body.append(container); app.mount(container)
  apps.push({ app, container })
  await settle()
  const state = () => app._instance.subTree.component.subTree.component.setupState
  return { container, state, async click(selector) { container.querySelector(selector).click(); await settle() } }
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  Object.values(mocks.api).forEach(mock => mock.mockReset().mockResolvedValue({ data: [] }))
  Object.values(mocks.folders).forEach(mock => mock.mockReset().mockResolvedValue({ data: [] }))
  Object.values(mocks.message).forEach(mock => mock.mockReset())
  mocks.confirm.mockReset().mockResolvedValue(true)
  mocks.setCurrentKey.mockReset(); mocks.expand.mockReset(); mocks.resetEditors.mockReset()
  resetTree()
  mocks.folders.getFolderTree.mockImplementation(async () => ({ data: structuredClone(tree) }))
  mocks.api.getApiCase.mockImplementation(async (_project, _api, id) => ({ data: { ...savedCase(id), id } }))
  mocks.api.createApiCase.mockImplementation(async (_project, apiId, payload) => {
    const result = { ...savedCase(2, payload.request), id: 2, name: payload.name, api_id: apiId, response_snapshot: payload.response }
    tree[0].children[0].children.push({ ...result, id: 'api_case_2', raw_id: 2 })
    return { data: result }
  })
  mocks.api.updateApiCase.mockImplementation(async (_project, _api, id, payload) => ({ data: { ...savedCase(id, payload.request), id, name: payload.name } }))
  mocks.api.testApi.mockResolvedValue({ data: { response: { status_code: 200, body: false, headers: {}, size: 5 } } })
  mocks.api.testApiCase.mockResolvedValue({ data: { response: { status_code: 200, body: null, headers: {}, size: 0 } } })
})
afterEach(() => { apps.splice(0).forEach(({ app, container }) => { app.unmount(); container.remove() }); vi.unstubAllGlobals() })

describe('saving API request variants as independent cases', () => {
  it('requires a name, snapshots current edits and false responses, refreshes and opens the child without saving the source API', async () => {
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    page.state().activeTab.editableApi.body = false
    page.state().activeTab.editableApi.headers = { 'X-Variant': 'current' }
    await page.click('[data-send]')
    await page.click('[data-save-as-case]')
    expect(page.container.querySelector('[data-dialog="保存为用例"] label').textContent).toBe('保存响应')
    expect(page.state().saveCaseResponse).toBe(true)
    page.state().saveCaseName = '   '
    await page.state().confirmSaveAsCase()
    expect(mocks.api.createApiCase).not.toHaveBeenCalled()
    expect(page.state().saveCaseNameError).toBe('请输入用例名称')
    page.state().saveCaseName = '  空布尔请求  '
    await page.state().confirmSaveAsCase(); await settle()
    expect(mocks.api.createApiCase).toHaveBeenCalledWith(1, 1, expect.objectContaining({ name: '空布尔请求',
      request: expect.objectContaining({ body: false, headers: { 'X-Variant': 'current' } }), save_response: true,
      response: expect.objectContaining({ status_code: 200, body: false }) }))
    expect(mocks.api.createApiCase.mock.calls[0][2].request).not.toHaveProperty('assertions')
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(page.state().activeTab).toMatchObject({ type: 'api_case', rawId: 2, apiId: 1 })
    expect(page.container.querySelector('[data-node="api_case_2"]')).not.toBeNull()
    expect(mocks.setCurrentKey).toHaveBeenLastCalledWith('api_case_2')
    expect(mocks.expand).toHaveBeenCalledWith('parent')
    expect(page.state().openTabs.find(tab => tab.type === 'api').modified).toBe(true)
  })

  it('allows no response, preserves a null request body and supports opting out of response saving', async () => {
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    page.state().activeTab.editableApi.body = null
    await page.click('[data-save-as-case]')
    expect(page.state().canSaveCaseResponse).toBe(false)
    await page.state().confirmSaveAsCase(); await settle()
    expect(mocks.api.createApiCase.mock.calls[0][2]).toMatchObject({ save_response: true, response: null, request: { body: null } })
    await page.click('[data-tab="api_1"]')
    await page.click('[data-send]')
    await page.click('[data-save-as-case]')
    page.state().saveCaseResponse = false
    await page.state().confirmSaveAsCase(); await settle()
    expect(mocks.api.createApiCase.mock.calls[1][2]).toMatchObject({ save_response: false, response: null })
  })

  it.each([false, 0, ''])('captures a displayed response example with value %s', async body => {
    tree[0].children[0].response_example = body
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    await page.click('[data-save-as-case]')
    await page.state().confirmSaveAsCase(); await settle()
    expect(mocks.api.createApiCase.mock.calls[0][2].response).toMatchObject({ body, status_code: 0 })
  })

  it('keeps same-ID API and case tabs independent for selection, saving, sending and deletion', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    await page.click('[data-node="api_case_1"]')
    expect(page.state().openTabs).toHaveLength(2)
    expect(page.container.querySelector('[data-is-case="true"]')).not.toBeNull()
    page.state().activeTab.editableApi.body = { variant: 2 }
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, cancelable: true })); await settle()
    expect(mocks.api.updateApiCase).toHaveBeenCalledWith(1, 1, 1, expect.objectContaining({ request: expect.objectContaining({ body: { variant: 2 } }) }))
    expect(mocks.api.updateApiCase.mock.calls[0][3]).not.toHaveProperty('save_response')
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    await page.click('[data-send]')
    expect(mocks.api.testApiCase).toHaveBeenCalledWith(1, 1, 1, expect.objectContaining({ request: {} }), { includeRequestSnapshot: true })
    expect(mocks.api.testApi).not.toHaveBeenCalled()
    await page.click('[data-tab="api_1"]')
    expect(mocks.setCurrentKey).toHaveBeenLastCalledWith('api_1')
    await page.state().deleteApiCaseConfirm(savedCase(1)); await settle()
    expect(mocks.api.deleteApiCase).toHaveBeenCalledWith(1, 1, 1)
    expect(page.state().openTabs).toHaveLength(1)
    expect(page.state().activeTab.type).toBe('api')
  })

  it('blocks saving from existing cases or unsaved API sources', async () => {
    tree[0].children[0].children.push(savedCase(9))
    const page = await mountPage()
    page.state().openNewTab()
    page.state().showSaveAsCase()
    expect(page.state().saveCaseDialogVisible).toBe(false)
    expect(mocks.message.info).toHaveBeenCalledWith('请先按 Ctrl/Cmd+S 保存接口，再保存为用例')
    await page.click('[data-node="api_case_9"]')
    expect(page.container.querySelector('[data-save-as-case]')).toBeNull()
    page.state().showSaveAsCase()
    expect(page.state().saveCaseDialogVisible).toBe(false)
    page.state().saveCaseSourceTabId = page.state().activeTab.id
    page.state().saveCaseName = '不能从用例另存'
    await page.state().confirmSaveAsCase()
    expect(mocks.api.createApiCase).not.toHaveBeenCalled()
  })

  it('shows every source folder and the source API, updating the path after the tree changes', async () => {
    const api = sourceApi()
    api.children.push(savedCase(1))
    tree = [{ type: 'folder', raw_id: 8, id: 'folder_8', name: '一级模块', children: [
      { type: 'folder', raw_id: 9, id: 'folder_9', name: '二级模块', children: [api] },
    ] }]
    const page = await mountPage()
    await page.click('[data-node="api_case_1"]')
    expect(page.state().caseBreadcrumbs).toEqual([
      { id: 'folder_8', name: '一级模块', type: 'folder' },
      { id: 'folder_9', name: '二级模块', type: 'folder' },
      { id: 'api_1', name: '查询用户', type: 'api' },
    ])
    expect(page.container.querySelector('[data-case-breadcrumb]').textContent).toBe('一级模块 > 二级模块 > 查询用户 > 用户用例')
    tree[0].name = '改名后的模块'
    tree[0].children[0].children[0].name = '新版查询用户'
    await page.state().loadTree(); await settle()
    expect(page.container.querySelector('[data-case-breadcrumb]').textContent).toBe('改名后的模块 > 二级模块 > 新版查询用户 > 用户用例')
    tree = [api]
    await page.state().loadTree(); await settle()
    expect(page.container.querySelector('[data-case-breadcrumb]').textContent).toBe('新版查询用户 > 用户用例')
  })

  it.each(['ctrlKey', 'metaKey'])('renames the case with %s+S and refreshes the tree without saving the API', async modifier => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    await page.click('[data-node="api_case_1"]')
    page.state().activeTab.editableApi.name = '新的用例名称'
    mocks.api.updateApiCase.mockImplementation(async (_project, _api, id, payload) => {
      tree[0].children[0].children[0].name = payload.name
      return { data: { ...savedCase(id), id, name: payload.name } }
    })
    mocks.folders.getFolderTree.mockClear()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', [modifier]: true, cancelable: true })); await settle()
    expect(mocks.api.updateApiCase).toHaveBeenCalledWith(1, 1, 1, expect.objectContaining({ name: '新的用例名称', request: {} }))
    expect(mocks.folders.getFolderTree).toHaveBeenCalledTimes(1)
    expect(page.container.querySelector('[data-node="api_case_1"]').textContent).toBe('新的用例名称')
    expect(page.container.querySelector('[data-case-breadcrumb]').textContent).toBe('模块 > 查询用户 > 新的用例名称')
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(mocks.api.createApiCase).not.toHaveBeenCalled()
  })

  it('keeps the dialog bound to its source tab and freezes its payload while creation is in flight', async () => {
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3, name: '另一个接口' })
    const page = await mountPage(), pending = deferred()
    const create = mocks.api.createApiCase.getMockImplementation()
    mocks.api.createApiCase.mockImplementation((...args) => pending.promise.then(() => create(...args)))
    await page.click('[data-node="api_1"]')
    const source = page.state().activeTab
    source.editableApi.body = { version: 'submitted' }
    await page.click('[data-save-as-case]')
    await page.click('[data-node="api_3"]')
    const other = page.state().activeTab
    other.editableApi.body = { version: 'other-tab' }
    const saving = page.state().confirmSaveAsCase()
    await settle()
    source.editableApi.body.version = 'new-unsaved-edit'
    expect(mocks.api.createApiCase).toHaveBeenCalledWith(1, 1, expect.objectContaining({
      request: expect.objectContaining({ body: { version: 'submitted' } })
    }))
    pending.resolve(); await saving; await settle()
    expect(source.editableApi.body).toEqual({ version: 'new-unsaved-edit' })
    expect(source.modified).toBe(true)
    expect(other.editableApi.body).toEqual({ version: 'other-tab' })
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(page.state().activeTab.apiId).toBe(1)
  })

  it('updates only the submitted case and retains later edits as dirty when tabs change in flight', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage(), pending = deferred()
    mocks.api.updateApiCase.mockReturnValue(pending.promise)
    await page.click('[data-node="api_1"]')
    const source = page.state().activeTab
    await page.click('[data-node="api_case_1"]')
    const apiCase = page.state().activeTab
    apiCase.editableApi.body = { version: 'submitted' }
    const saving = page.state().saveApiChanges()
    await settle()
    apiCase.editableApi.body.version = 'still-unsaved'
    await page.click('[data-tab="api_1"]')
    pending.resolve({ data: { ...savedCase(1), id: 1 } }); await saving; await settle()
    expect(page.state().activeTab).toBe(source)
    expect(source.editableApi.body).toEqual({ id: 1 })
    expect(apiCase.editableApi.body).toEqual({ version: 'still-unsaved' })
    expect(apiCase.modified).toBe(true)
    expect(mocks.api.updateApiCase.mock.calls[0][3].request.body).toEqual({ version: 'submitted' })
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
  })

  it('keeps a rename free of request overrides and refreshes current source API fields from the server', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    await page.click('[data-node="api_case_1"]')
    page.state().activeTab.editableApi.name = '重命名用例'
    mocks.api.updateApiCase.mockResolvedValue({ data: { ...savedCase(1, {
      headers: { 'X-Parent': 'updated' }, path: '/users/latest',
    }), id: 1, name: '重命名用例', folder_id: 4 } })
    await page.state().saveApiChanges(); await settle()
    expect(mocks.api.updateApiCase).toHaveBeenCalledWith(1, 1, 1, expect.objectContaining({ name: '重命名用例', request: {} }))
    expect(page.state().activeTab.editableApi).toMatchObject({ headers: { 'X-Parent': 'updated' }, path: '/users/latest', body: false })
    expect(page.state().activeTab.folderId).toBe(4)
    expect(page.state().activeTab.modified).toBe(false)
    expect(mocks.resetEditors).toHaveBeenCalledTimes(1)
  })

  it('refreshes unchanged inherited fields without discarding in-flight request edits', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage(), pending = deferred()
    await page.click('[data-node="api_case_1"]')
    const apiCase = page.state().activeTab
    apiCase.editableApi.body = { version: 'submitted' }
    mocks.api.updateApiCase.mockReturnValue(pending.promise)
    const saving = page.state().saveApiChanges()
    await settle()
    apiCase.editableApi.body = { version: 'new-edit' }
    apiCase.editableApi.params = { page: 2 }
    pending.resolve({ data: { ...savedCase(1, { body: { version: 'submitted' }, headers: { 'X-Parent': 'latest' } }), id: 1 } })
    await saving; await settle()
    expect(mocks.api.updateApiCase.mock.calls[0][3].request).toEqual({ body: { version: 'submitted' } })
    expect(apiCase.editableApi).toMatchObject({ body: { version: 'new-edit' }, params: { page: 2 }, headers: { 'X-Parent': 'latest' } })
    expect(apiCase.modified).toBe(true)
    mocks.api.updateApiCase.mockResolvedValue({ data: { ...savedCase(1, apiCase.editableApi), id: 1 } })
    await page.state().saveApiChanges(); await settle()
    expect(mocks.api.updateApiCase.mock.calls[1][3].request).toEqual({ body: { version: 'new-edit' }, params: { page: 2 } })
  })

  it('keeps an in-flight response on its originating tab and blocks shortcut resubmission', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage(), pending = deferred()
    mocks.api.testApi.mockReturnValue(pending.promise)
    await page.click('[data-node="api_1"]')
    const source = page.state().activeTab
    source.editableApi.body = false
    const sending = page.state().sendRequest()
    await settle()
    source.editableApi.body = { afterSend: true }
    await page.click('[data-node="api_case_1"]')
    const apiCase = page.state().activeTab
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', metaKey: true, cancelable: true })); await settle()
    expect(mocks.api.testApi).toHaveBeenCalledTimes(1)
    expect(mocks.api.testApiCase).not.toHaveBeenCalled()
    pending.resolve({ data: { response: { status_code: 200, body: null }, request_snapshot_available: true,
      request_snapshot: { method: 'POST', url: 'https://example.test/users', body: false, body_type: 'json' },
    } }); await sending; await settle()
    expect(page.state().activeTab).toBe(apiCase)
    expect(apiCase.responseData.responseSnapshot).toBeNull()
    expect(source.responseData.responseSnapshot).toEqual({ status_code: 200, body: null })
    expect(source.responseData.requestInfo.body).toBe(false)
    expect(source.responseData.requestInfo.body_type).toBe('json')
    expect(source.editableApi.body).toEqual({ afterSend: true })
  })

  it('executes a case with only unsaved overrides and leaves inherited target resolution to the server', async () => {
    tree[0].children[0].children.push(savedCase(1, { base_url: '' }))
    mocks.api.getApiCase.mockResolvedValue({ data: { ...savedCase(1, { base_url: '' }), id: 1 } })
    const page = await mountPage()
    await page.click('[data-node="api_case_1"]')
    await page.click('[data-send]')
    expect(mocks.api.testApiCase).toHaveBeenCalledWith(1, 1, 1, { request: {}, environment_id: undefined }, { includeRequestSnapshot: true })
    expect(mocks.message.info).not.toHaveBeenCalled()
    page.state().activeTab.editableApi.params = { page: 2 }
    await page.click('[data-send]')
    expect(mocks.api.testApiCase.mock.calls[1][3]).toEqual({ request: { params: { page: 2 } }, environment_id: undefined })
    expect(mocks.api.testApi).not.toHaveBeenCalled()
  })

  it.each(['api', 'api_case'])('uses the actual server request snapshot for %s without restoring values from the editor', async type => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const tab = page.state().activeTab
    tab.editableApi.path = '/draft'
    tab.editableApi.headers = { Authorization: 'Bearer editor-value' }
    const snapshot = { method: 'POST', url: 'https://resolved.example.test/users?q=encoded',
      params: { q: 'encoded' }, headers: { Authorization: 'Bearer actual-test-value', Cookie: 'actual-session=test-only' },
      body: { password: 'actual-test-password' }, body_type: 'json', body_bytes: '{"password":"actual-test-password"}',
      body_provided: true, url_includes_params: true }
    const method = type === 'api' ? mocks.api.testApi : mocks.api.testApiCase
    method.mockResolvedValue({ data: { response: { status_code: 200, body: {} },
      request: { ...snapshot, headers: { Authorization: '<redacted>' }, body: { password: '<redacted>' } },
      request_snapshot: snapshot, request_snapshot_available: true,
    } })
    await page.state().sendRequest(); await settle()
    tab.editableApi.headers.Authorization = 'Bearer edited-again'
    tab.editableApi.body = { password: 'edited-again' }
    expect(tab.responseData.requestInfo).toEqual(snapshot)
    expect(tab.responseData.requestInfo).not.toBe(snapshot)
    expect(tab.responseData.requestSnapshotUnavailable).toBe(false)
    expect(method.mock.calls[0].at(-1)).toEqual({ includeRequestSnapshot: true })
  })

  it('does not invent a full request from a stored redacted result or an edited draft', async () => {
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    const tab = page.state().activeTab
    tab.editableApi.headers = { Authorization: 'Bearer draft-must-not-be-used' }
    mocks.api.testApi.mockResolvedValue({ data: { response: { status_code: 200, body: {} },
      request: { method: 'POST', url: 'https://example.test/history', headers: { Authorization: '<redacted>' } },
      request_snapshot: null, request_snapshot_available: false,
    } })
    await page.state().sendRequest(); await settle()
    expect(tab.responseData.requestInfo).toBeNull()
    expect(tab.responseData.requestSnapshotUnavailable).toBe(true)
    expect(tab.responseData.statusCode).toBe(200)
  })

  it('does not present a request draft as actual transport evidence after a lost platform response', async () => {
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    mocks.api.testApi.mockRejectedValue(new Error('Synthetic response loss'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      await page.state().sendRequest(); await settle()
      expect(page.state().activeTab.responseData.requestInfo).toBeNull()
      expect(page.state().activeTab.responseData.requestSnapshotUnavailable).toBe(true)
    } finally { log.mockRestore() }
  })
})
