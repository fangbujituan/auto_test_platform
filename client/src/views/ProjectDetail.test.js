// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: Object.fromEntries(['getApis', 'createApi', 'updateApi', 'deleteApi', 'getApiCategories', 'testApi',
    'getApiCase', 'createApiCase', 'updateApiCase', 'deleteApiCase', 'testApiCase', 'testApiDraft'].map(key => [key, vi.fn()])),
  folders: Object.fromEntries(['getFolderTree', 'createFolder', 'updateFolder', 'reorderFolders', 'deleteFolder', 'initProjectFolders'].map(key => [key, vi.fn()])),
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
    props: ['editableApi', 'isCase', 'isNew', 'caseBreadcrumbs'], emits: ['save-as-case', 'send', 'save'],
    setup(props, { emit, expose }) {
      expose({ resetEditors: mocks.resetEditors })
      return () => h('section', { 'data-is-case': String(props.isCase) }, [
        props.isCase
          ? h('nav', { 'data-case-breadcrumb': '' }, [...(props.caseBreadcrumbs || []).map(crumb => crumb.name), props.editableApi.name].join(' > '))
          : !props.isNew ? h('button', { 'data-save-as-case': '', onClick: () => emit('save-as-case') }, '保存为用例') : null,
        props.isNew && !props.isCase ? h('button', { 'data-save-api': '', onClick: () => emit('save') }, '保存接口') : null,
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
function deferred() { let resolve, reject; const promise = new Promise((done, fail) => { resolve = done; reject = fail }); return { promise, resolve, reject } }
async function mountPage(path = '/projects/1', { realTree = false } = {}) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/projects/:projectId', component: ProjectDetail }] })
  await router.push(path)
  const app = createApp({ render: () => h(RouterView) })
  app.config.warnHandler = () => {}
  app.directive('loading', () => {})
  for (const name of ['ElIcon', 'ElTag', 'ElDropdown', 'ElForm', 'ElFormItem', 'ElDescriptions', 'ElDescriptionsItem', 'ElText', 'ElAlert']) app.component(name, Slot)
  for (const name of ['ElEmpty', 'ElDropdownMenu', 'ElTreeSelect']) app.component(name, Empty)
  app.component('ElDialog', Dialog)
  app.component('ElTree', realTree ? (await vi.importActual('element-plus')).ElTree : Tree)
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
  return { container, state, router,
    unmount() { apps.splice(apps.findIndex(item => item.app === app), 1); app.unmount(); container.remove() },
    async click(selector) { container.querySelector(selector).click(); await settle() },
  }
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
  mocks.api.testApiDraft.mockResolvedValue({ data: { response: { status_code: 200, body: false, headers: {}, size: 5 } } })
  mocks.api.testApiCase.mockResolvedValue({ data: { response: { status_code: 200, body: null, headers: {}, size: 0 } } })
})
afterEach(() => { apps.splice(0).forEach(({ app, container }) => { app.unmount(); container.remove() }); vi.unstubAllGlobals() })

describe('imported cURL draft actions', () => {
  const imported = (body = { version: 'imported' }) => ({ name: '导入的请求', method: 'POST',
    base_url: 'https://example.test', path: '/imported', headers: { 'X-Imported': 'yes' },
    params: { source: 'curl' }, body, body_type: 'json' })
  const noSavedResources = () => {
    expect(mocks.api.createApi).not.toHaveBeenCalled()
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(mocks.api.createApiCase).not.toHaveBeenCalled()
    expect(mocks.api.testApi).not.toHaveBeenCalled()
  }

  beforeEach(() => {
    mocks.api.createApi.mockImplementation(async (_project, payload) => {
      const result = { ...structuredClone(payload), id: 10 }
      const node = { ...result, type: 'api', id: 'api_10', raw_id: 10, children: [] }
      const folder = tree.find(item => item.type === 'folder' && item.raw_id === result.folder_id)
      if (folder) folder.children.push(node)
      else tree.push(node)
      return { data: result }
    })
  })

  it.each([false, 0, '', null])('sends an imported body of %s without saving the draft', async body => {
    const page = await mountPage()
    await page.click('[data-node="folder_1"]')
    page.state().handleCurlParsed(imported(body)); await settle()
    const draft = page.state().activeTab
    expect(page.container.querySelector('[data-save-api]')).not.toBeNull()
    expect(page.container.querySelector('[data-save-as-case]')).toBeNull()
    await page.click('[data-send]')
    expect(mocks.api.testApiDraft).toHaveBeenCalledExactlyOnceWith(1,
      expect.objectContaining({ body, method: 'POST', path: '/imported', headers: { 'X-Imported': 'yes' } }),
      { includeRequestSnapshot: true, draftId: draft.draftId })
    expect(draft).toMatchObject({ isNew: true, rawId: null, modified: true, folderId: 1,
      editableApi: { body }, responseData: { statusCode: 200, body: false } })
    expect(page.state().saveFolderDialogVisible).toBe(false)
    expect(page.router.currentRoute.value.query.api_id).toBeUndefined()
    noSavedResources()
  })

  it.each(['ctrlKey', 'metaKey'])('sends an unnamed draft with %s+Enter without requiring a saved API', async modifier => {
    const page = await mountPage()
    page.state().handleCurlParsed({ ...imported(), name: '' }); await settle()
    const key = new KeyboardEvent('keydown', { key: 'Enter', [modifier]: true, cancelable: true })
    window.dispatchEvent(key); await settle()
    expect(key.defaultPrevented).toBe(true)
    expect(mocks.api.testApiDraft).toHaveBeenCalledTimes(1)
    expect(page.state().activeTab.isNew).toBe(true)
    noSavedResources()
  })

  it('keeps the sent request and response bound to the original draft while editing and switching tabs', async () => {
    const page = await mountPage()
    page.state().handleCurlParsed(imported()); await settle()
    const draft = page.state().activeTab, pending = deferred()
    mocks.api.testApiDraft.mockReturnValueOnce(pending.promise)
    const sending = page.state().sendRequest()
    await page.state().sendRequest()
    expect(mocks.api.testApiDraft).toHaveBeenCalledTimes(1)
    draft.editableApi.body.version = 'edited-during-send'
    await page.click('[data-node="api_1"]')
    const other = page.state().activeTab
    pending.resolve({ data: { response: { status_code: 200, body: { received: 'imported' } } } })
    await sending; await settle()
    expect(mocks.api.testApiDraft.mock.calls[0][1].body).toEqual({ version: 'imported' })
    expect(draft).toMatchObject({ isNew: true, modified: true, editableApi: { body: { version: 'edited-during-send' } },
      responseData: { body: { received: 'imported' } } })
    expect(page.state().activeTab).toBe(other)
    expect(other.responseData.body).toBeNull()
    noSavedResources()
  })

  it('preserves a failed draft and retries debugging without creating resources', async () => {
    const page = await mountPage()
    page.state().handleCurlParsed(imported()); await settle()
    const draft = page.state().activeTab
    mocks.api.testApiDraft.mockRejectedValueOnce(new Error('连接失败'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      await page.state().sendRequest(); await settle()
      expect(draft).toMatchObject({ isNew: true, rawId: null, modified: true, editableApi: imported() })
      expect(page.state().testingApi).toBe(false)
      await page.state().sendRequest(); await settle()
      expect(mocks.api.testApiDraft).toHaveBeenCalledTimes(2)
      expect(mocks.api.testApiDraft.mock.calls[0][2].draftId).toBe(mocks.api.testApiDraft.mock.calls[1][2].draftId)
      noSavedResources()
    } finally { log.mockRestore() }
  })

  it('uses separate submission identities for each new draft', async () => {
    const page = await mountPage()
    for (let i = 0; i < 2; i++) {
      page.state().handleCurlParsed(imported()); await settle()
      await page.state().sendRequest()
    }
    const ids = mocks.api.testApiDraft.mock.calls.map(call => call[2].draftId)
    expect(ids.every(Boolean)).toBe(true)
    expect(new Set(ids).size).toBe(2)
    noSavedResources()
  })

  it('hides Save as case and rejects programmatic attempts to create a case from a draft', async () => {
    const page = await mountPage()
    page.state().handleCurlParsed(imported()); await settle()
    page.state().showSaveAsCase()
    expect(page.state().saveCaseDialogVisible).toBe(false)
    page.state().saveCaseSourceTabId = page.state().activeTab.id
    page.state().saveCaseName = '不能从草稿创建'
    await page.state().confirmSaveAsCase()
    expect(page.container.querySelector('[data-save-as-case]')).toBeNull()
    noSavedResources()
  })

  it.each([
    ['button', null], ['button', 1], ['metaKey', null], ['metaKey', 1], ['ctrlKey', null], ['ctrlKey', 1],
  ])('opens directory selection via %s with current folder %s and cancellation never saves', async (action, folderId) => {
    const page = await mountPage()
    if (folderId) await page.click('[data-node="folder_1"]')
    page.state().handleCurlParsed(imported()); await settle()
    if (action === 'button') await page.click('[data-save-api]')
    else {
      const key = new KeyboardEvent('keydown', { key: 's', [action]: true, cancelable: true })
      window.dispatchEvent(key); await settle()
      expect(key.defaultPrevented).toBe(true)
    }
    expect(page.state().saveFolderDialogVisible).toBe(true)
    expect(page.state().selectedSaveFolderId).toBe(folderId)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', metaKey: true, cancelable: true }))
    await settle()
    expect(page.state().saveFolderDialogVisible).toBe(true)
    const cancel = [...page.container.querySelectorAll('[data-dialog="选择保存目录"] button')].find(button => button.textContent === '取消')
    cancel.click(); await settle()
    expect(page.state().saveFolderDialogVisible).toBe(false)
    expect(page.state().activeTab.isNew).toBe(true)
    noSavedResources()
  })

  it.each([false, 0, '', null])('persists a debug response body of %s only after confirming directory selection', async body => {
    const page = await mountPage()
    page.state().handleCurlParsed(imported()); await settle()
    mocks.api.testApiDraft.mockResolvedValueOnce({ data: { response: { status_code: 200, body } } })
    await page.click('[data-send]')
    await page.click('[data-save-api]')
    noSavedResources()
    page.state().selectedSaveFolderId = 1
    await page.state().confirmSaveFolder(); await settle()
    expect(mocks.api.createApi).toHaveBeenCalledExactlyOnceWith(1, expect.objectContaining({ folder_id: 1, response_example: body }))
    expect(page.state().activeTab).toMatchObject({ isNew: false, rawId: 10, modified: false, responseData: { body } })
    expect(page.container.querySelector('[data-save-as-case]')).not.toBeNull()
    expect(page.router.currentRoute.value.query.api_id).toBe('10')
  })

  it('keeps the directory dialog on save failure and preserves source edits during a retry', async () => {
    const page = await mountPage()
    page.state().handleCurlParsed(imported()); await settle()
    const draft = page.state().activeTab
    await page.click('[data-save-api]')
    page.state().selectedSaveFolderId = 1
    mocks.api.createApi.mockRejectedValueOnce(new Error('保存失败'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      await page.state().confirmSaveFolder(); await settle()
      expect(page.state().saveFolderDialogVisible).toBe(true)
      expect(draft.isNew).toBe(true)
      const pending = deferred(), create = mocks.api.createApi.getMockImplementation()
      mocks.api.createApi.mockImplementationOnce((...args) => pending.promise.then(() => create(...args)))
      const saving = page.state().confirmSaveFolder()
      await page.state().confirmSaveFolder()
      expect(mocks.api.createApi).toHaveBeenCalledTimes(2)
      draft.editableApi.body.version = 'edited-during-save'
      await page.click('[data-node="api_1"]')
      const other = page.state().activeTab
      pending.resolve(); await saving; await settle()
      expect(page.state().saveFolderDialogVisible).toBe(false)
      expect(draft).toMatchObject({ isNew: false, folderId: 1, rawId: 10, modified: true })
      expect(draft._snapshot.body).toEqual({ version: 'imported' })
      expect(draft.editableApi.body).toEqual({ version: 'edited-during-save' })
      expect(page.state().activeTab).toBe(other)
      expect(mocks.api.testApi).not.toHaveBeenCalled()
      expect(mocks.api.createApiCase).not.toHaveBeenCalled()
    } finally { log.mockRestore() }
  })
})

describe('saving the latest response with the page save shortcut', () => {
  function installResponseStorage() {
    const api = tree[0].children[0]
    api.response_example = { saved: 'original' }
    const apiCase = { ...savedCase(1), response_snapshot: { status_code: 200, body: { saved: 'original' }, headers: {} } }
    api.children.push(apiCase)
    mocks.api.getApiCase.mockImplementation(async () => ({ data: { ...structuredClone(apiCase), id: 1 } }))
    mocks.api.updateApi.mockImplementation(async (_project, id, payload) => {
      Object.assign(api, structuredClone(payload))
      return { data: { ...structuredClone(api), id } }
    })
    mocks.api.updateApiCase.mockImplementation(async (_project, _api, id, payload) => {
      apiCase.name = payload.name
      apiCase.request = { ...apiCase.request, ...structuredClone(payload.request) }
      if (payload.save_response) apiCase.response_snapshot = structuredClone(payload.response)
      return { data: { ...structuredClone(apiCase), id } }
    })
    return { api, apiCase }
  }

  function methods(type) {
    return type === 'api'
      ? { send: mocks.api.testApi, save: mocks.api.updateApi, payload: 2 }
      : { send: mocks.api.testApiCase, save: mocks.api.updateApiCase, payload: 3 }
  }

  it.each([
    ['api', 'metaKey'], ['api', 'ctrlKey'], ['api_case', 'metaKey'], ['api_case', 'ctrlKey'],
  ])('overwrites the %s response with %s+S and restores the latest saved value', async (type, modifier) => {
    installResponseStorage()
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab
    const request = JSON.parse(JSON.stringify(resource.editableApi))
    const method = methods(type)
    expect(resource.modified).toBe(false)
    for (const version of [1, 2]) {
      const response = { status_code: 422, body: { version }, body_raw: `{"version":${version}}`,
        headers: { 'content-type': 'application/json', 'x-response': String(version) }, size: 13, elapsed_ms: 12 }
      method.send.mockResolvedValue({ data: { response } })
      await page.click('[data-send]')
      expect(resource.modified).toBe(true)
      const unload = new Event('beforeunload', { cancelable: true })
      window.dispatchEvent(unload)
      expect(unload.defaultPrevented).toBe(true)
      const key = new KeyboardEvent('keydown', { key: 's', [modifier]: true, cancelable: true })
      window.dispatchEvent(key)
      await vi.waitFor(() => expect(resource.modified).toBe(false))
      expect(key.defaultPrevented).toBe(true)
      const payload = method.save.mock.calls.at(-1)[method.payload]
      if (type === 'api') expect(payload.response_example).toEqual(response.body)
      else expect(payload).toMatchObject({ request: {}, save_response: true, response })
      expect(resource.editableApi).toEqual(request)
      expect(resource.rawId).toBe(1)
    }
    expect(method.save).toHaveBeenCalledTimes(2)
    expect(mocks.api.createApi).not.toHaveBeenCalled()
    expect(mocks.api.createApiCase).not.toHaveBeenCalled()
    page.state().closeTab(resource.id); await settle()
    await page.click(`[data-node="${type}_1"]`)
    expect(page.state().activeTab.responseData.body).toEqual({ version: 2 })
    expect(page.state().activeTab.modified).toBe(false)
    if (type === 'api_case') expect(page.state().activeTab.responseData).toMatchObject({
      statusCode: 422, bodyRaw: '{"version":2}', headers: { 'x-response': '2' }, size: 13,
    })
    const reopened = await mountPage(page.router.currentRoute.value.fullPath)
    expect(reopened.state().activeTab.responseData.body).toEqual({ version: 2 })
  })

  it.each([false, 0, '', null])('keeps a response body of %s when saving an API', async body => {
    const storage = installResponseStorage()
    const page = await mountPage('/projects/1?api_id=1')
    mocks.api.testApi.mockResolvedValue({ data: { response: { status_code: 200, body, headers: {} } } })
    await page.click('[data-send]')
    await page.state().saveApiChanges(); await settle()
    expect(mocks.api.updateApi.mock.calls[0][2]).toHaveProperty('response_example', body)
    expect(storage.api.response_example).toBe(body)
    const reopened = await mountPage('/projects/1?api_id=1')
    expect(reopened.state().activeTab.responseData.body).toBe(body)
  })

  it.each(['api', 'api_case'])('keeps the stored %s response when saving only configuration or a transport error', async type => {
    const storage = installResponseStorage()
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab
    const method = methods(type)
    resource.editableApi.name = '只修改名称'
    await page.state().saveApiChanges(); await settle()
    let payload = method.save.mock.calls.at(-1)[method.payload]
    expect(payload).not.toHaveProperty(type === 'api' ? 'response_example' : 'save_response')
    expect(payload).not.toHaveProperty('response')
    method.send.mockRejectedValueOnce(new Error('Transport failed'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      await page.click('[data-send]')
      resource.editableApi.description = '仍可修改配置'
      await page.state().saveApiChanges(); await settle()
      payload = method.save.mock.calls.at(-1)[method.payload]
      expect(payload).not.toHaveProperty(type === 'api' ? 'response_example' : 'save_response')
      expect(payload).not.toHaveProperty('response')
      expect(storage.api.response_example).toEqual({ saved: 'original' })
      expect(storage.apiCase.response_snapshot.body).toEqual({ saved: 'original' })
    } finally { log.mockRestore() }
  })

  it.each(['api', 'api_case'])('retains the unsaved %s response after a failed save and retries it', async type => {
    installResponseStorage()
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab
    const method = methods(type)
    const response = { status_code: 200, body: { latest: true }, headers: {} }
    method.send.mockResolvedValue({ data: { response } })
    await page.click('[data-send]')
    method.save.mockRejectedValueOnce(new Error('Save failed'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      await page.state().saveApiChanges(); await settle()
      expect(resource.modified).toBe(true)
      expect(resource.responseData.body).toEqual({ latest: true })
      await page.state().saveApiChanges(); await settle()
      expect(resource.modified).toBe(false)
      expect(method.save.mock.calls[1][method.payload]).toMatchObject(type === 'api'
        ? { response_example: response.body } : { save_response: true, response })
    } finally { log.mockRestore() }
  })

  it.each(['api', 'api_case'])('keeps a newer %s response dirty when an older save finishes on another tab', async type => {
    installResponseStorage()
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3, name: '另一接口' })
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab, method = methods(type), pending = deferred()
    const persist = method.save.getMockImplementation()
    const first = { status_code: 200, body: { version: 1 }, headers: {} }
    const second = { status_code: 201, body: { version: 2 }, headers: { 'x-latest': 'yes' } }
    method.send.mockResolvedValueOnce({ data: { response: first } }).mockResolvedValueOnce({ data: { response: second } })
    await page.click('[data-send]')
    method.save.mockImplementationOnce((...args) => pending.promise.then(() => persist(...args)))
    const saving = page.state().saveApiChanges()
    await settle()
    await page.click('[data-send]')
    await page.click('[data-node="api_3"]')
    const other = page.state().activeTab
    pending.resolve(); await saving; await settle()
    expect(page.state().activeTab).toBe(other)
    expect(resource.responseData.body).toEqual({ version: 2 })
    expect(resource.modified).toBe(true)
    expect(other.modified).toBe(false)
    expect(method.save.mock.calls[0][method.payload]).toMatchObject(type === 'api'
      ? { response_example: first.body } : { save_response: true, response: first })
    await page.click(`[data-tab="${type}_1"]`)
    await page.state().saveApiChanges(); await settle()
    expect(method.save.mock.calls[1][method.payload]).toMatchObject(type === 'api'
      ? { response_example: second.body } : { save_response: true, response: second })
    expect(resource.modified).toBe(false)
  })
})

describe('shareable API resource URLs', () => {
  it.each([
    ['api', '?projectName=testProject&api_id=1'],
    ['api_case', '?projectName=testProject&api_id=1&case_id=1'],
  ])('opens the exact %s from a shared URL and restores it in a fresh page', async (type, query) => {
    tree[0].children[0].children.push(savedCase(1))
    const path = `/projects/1${query}`
    const page = await mountPage(path)
    await vi.waitFor(() => expect(page.state().activeTab).toMatchObject({ type, rawId: 1, apiId: 1 }))
    expect(page.state().openTabs).toHaveLength(1)
    expect(mocks.setCurrentKey).toHaveBeenLastCalledWith(`${type}_1`)
    expect(mocks.expand).toHaveBeenCalledWith('parent')
    expect(page.router.currentRoute.value.fullPath).toBe(path)

    const refreshed = await mountPage(page.router.currentRoute.value.fullPath)
    await vi.waitFor(() => expect(refreshed.state().activeTab).toMatchObject({ type, rawId: 1, apiId: 1 }))
    expect(refreshed.state().openTabs).toHaveLength(1)
    expect(refreshed.container.querySelector(`[data-is-case="${type === 'api_case'}"]`)).not.toBeNull()
  })

  it('updates the URL on tree and tab selection and preserves drafts across browser back and forward', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage('/projects/1?projectName=testProject&origin=shared')
    await page.click('[data-node="api_1"]')
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject', origin: 'shared', api_id: '1' }))
    const apiTab = page.state().activeTab
    apiTab.editableApi.body = { unsaved: true }
    await page.click('[data-node="api_case_1"]')
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toMatchObject({ api_id: '1', case_id: '1' }))
    expect(page.state().openTabs).toHaveLength(2)

    page.router.back()
    await vi.waitFor(() => {
      expect(page.router.currentRoute.value.query.case_id).toBeUndefined()
      expect(page.state().activeTab).toBe(apiTab)
    })
    expect(apiTab.editableApi.body).toEqual({ unsaved: true })
    expect(apiTab.modified).toBe(true)
    page.router.forward()
    await vi.waitFor(() => expect(page.state().activeTab).toMatchObject({ type: 'api_case', rawId: 1 }))
    expect(page.router.currentRoute.value.query.case_id).toBe('1')
    expect(page.state().openTabs).toHaveLength(2)
    await page.click('[data-tab="api_1"]')
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject', origin: 'shared', api_id: '1' }))
    expect(apiTab.editableApi.body).toEqual({ unsaved: true })
  })

  it('keeps the URL aligned when closing the active or all tabs', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage('/projects/1?projectName=testProject')
    await page.click('[data-node="api_1"]')
    await page.click('[data-node="api_case_1"]')
    page.state().closeTab(page.state().activeTab.id)
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject', api_id: '1' }))
    expect(page.state().activeTab.type).toBe('api')
    page.state().closeAllTabs()
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject' }))
    expect(page.state().activeTab).toBeNull()
    expect(page.container.querySelector('[data-is-case]')).toBeNull()
  })

  it('keeps the latest tab choice when a previous URL navigation has not finished', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage('/projects/1?api_id=1')
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(1))
    const apiTab = page.state().activeTab
    await page.click('[data-node="api_case_1"]')
    await vi.waitFor(() => expect(page.router.currentRoute.value.query.case_id).toBe('1'))
    const caseTab = page.state().activeTab
    await page.click('[data-tab="api_1"]')
    await vi.waitFor(() => expect(page.router.currentRoute.value.query.case_id).toBeUndefined())
    page.state().switchTab(caseTab.id)
    page.state().switchTab(apiTab.id)
    await settle()
    await vi.waitFor(() => {
      expect(page.router.currentRoute.value.query).toEqual({ api_id: '1' })
      expect(page.state().activeTab).toBe(apiTab)
    })
  })

  it('does not share an unsaved API and adds its stable ID after saving', async () => {
    const page = await mountPage('/projects/1?projectName=testProject&api_id=1')
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(1))
    page.state().openNewTab(1)
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject' }))
    page.state().activeTab.editableApi.name = '新建接口'
    const draftId = page.state().activeTab.id
    mocks.api.createApi.mockImplementation(async (_project, payload) => {
      tree[0].children.push({ ...sourceApi(), ...payload, id: 'api_3', raw_id: 3 })
      return { data: { ...payload, id: 3 } }
    })
    await page.state().saveApiChanges()
    expect(page.state().saveFolderDialogVisible).toBe(true)
    await page.state().confirmSaveFolder()
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject', api_id: '3' }))
    expect(page.state().activeTab).toMatchObject({ id: draftId, rawId: 3, isNew: false })
  })

  it('dismisses the pending save-directory dialog on back navigation without saving the wrong API', async () => {
    const page = await mountPage('/projects/1?api_id=1')
    const existing = page.state().activeTab
    page.state().openNewTab()
    await vi.waitFor(() => expect(page.router.currentRoute.value.query.api_id).toBeUndefined())
    const draft = page.state().activeTab
    draft.editableApi.name = '待选择目录的草稿'
    await page.state().saveApiChanges()
    expect(page.state().saveFolderDialogVisible).toBe(true)
    page.router.back()
    await vi.waitFor(() => expect(page.state().activeTab).toBe(existing))
    expect(page.state().saveFolderDialogVisible).toBe(false)
    await page.state().confirmSaveFolder()
    expect(mocks.api.createApi).not.toHaveBeenCalled()
    expect(existing.rawId).toBe(1)
    expect(draft.isNew).toBe(true)
    expect(draft.editableApi.name).toBe('待选择目录的草稿')
  })

  it.each([
    'api_id=invalid', 'api_id=0', 'api_id=1&api_id=3', 'case_id=1',
    'api_id=1&case_id=999', 'api_id=3&case_id=1',
  ])('shows a resource error instead of stale details for %s', async query => {
    tree[0].children[0].children.push(savedCase(1))
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3 })
    const page = await mountPage('/projects/1?api_id=1')
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(1))
    await page.router.push(`/projects/1?${query}`)
    await vi.waitFor(() => expect(page.state().resourceError).toBeTruthy())
    expect(page.container.querySelector('[data-is-case]')).toBeNull()
    expect(page.router.currentRoute.value.fullPath).toBe(`/projects/1?${query}`)
    await page.router.push('/projects/1?api_id=1')
    await vi.waitFor(() => expect(page.state().resourceError).toBeFalsy())
    expect(page.container.querySelector('[data-is-case="false"]')).not.toBeNull()
  })

  it('restores the latest URL after an in-flight initial tree load', async () => {
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3 })
    const pending = deferred()
    mocks.folders.getFolderTree.mockReturnValueOnce(pending.promise)
    const page = await mountPage('/projects/1?api_id=1')
    expect(page.state().activeTab).toBeNull()
    await page.router.push('/projects/1?api_id=3')
    pending.resolve({ data: structuredClone(tree) })
    await vi.waitFor(() => expect(page.state().activeTab).toMatchObject({ type: 'api', rawId: 3 }))
    expect(page.router.currentRoute.value.query.api_id).toBe('3')
    expect(page.state().openTabs).toHaveLength(1)
  })

  it('keeps an unsaved tab opened before the initial directory finishes loading', async () => {
    const pending = deferred()
    mocks.folders.getFolderTree.mockReturnValueOnce(pending.promise)
    const page = await mountPage('/projects/1?projectName=testProject')
    page.state().openNewTab(1)
    const draft = page.state().activeTab
    draft.editableApi.name = '未保存草稿'
    pending.resolve({ data: structuredClone(tree) })
    await settle()
    expect(page.state().activeTab).toBe(draft)
    expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject' })
  })

  it('distinguishes a failed directory load from a missing resource and restores on retry', async () => {
    mocks.folders.getFolderTree.mockRejectedValueOnce(new Error('Network unavailable'))
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      const page = await mountPage('/projects/1?api_id=1')
      expect(page.state().resourceError).toContain('目录加载失败')
      expect(page.state().resourceLoading).toBe(false)
      expect(page.router.currentRoute.value.query.api_id).toBe('1')
      await page.state().retryRouteResource(); await settle()
      expect(page.state().resourceError).toBe('')
      expect(page.state().activeTab).toMatchObject({ type: 'api', rawId: 1 })
    } finally { log.mockRestore() }
  })

  it('does not save or execute the old tab while the linked case is loading or failed', async () => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage('/projects/1?api_id=1')
    let reject
    mocks.api.getApiCase.mockReturnValueOnce(new Promise((_, fail) => { reject = fail }))
    await page.router.push('/projects/1?api_id=1&case_id=1'); await settle()
    expect(page.state().activeTab).toBeNull()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, cancelable: true }))
    reject(new Error('Forbidden')); await settle()
    expect(page.state().resourceError).toContain('资源加载失败')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true, cancelable: true }))
    expect(mocks.api.testApi).not.toHaveBeenCalled()
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(page.state().openTabs).toHaveLength(1)
  })

  it('does not change another page URL when an in-flight case save completes after leaving', async () => {
    const page = await mountPage('/projects/1?api_id=1')
    page.router.addRoute({ path: '/other', component: Empty })
    const state = page.state(), pending = deferred()
    mocks.api.createApiCase.mockReturnValueOnce(pending.promise)
    state.showSaveAsCase()
    const saving = state.confirmSaveAsCase()
    await page.router.push('/other'); await settle()
    pending.resolve({ data: { ...savedCase(2), id: 2 } })
    await saving; await settle()
    expect(page.router.currentRoute.value.fullPath).toBe('/other')
  })

  it('does not reopen a case after a newer URL selects another API', async () => {
    tree[0].children[0].children.push(savedCase(1))
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3 })
    const pending = deferred()
    mocks.api.getApiCase.mockReturnValueOnce(pending.promise)
    const page = await mountPage('/projects/1?api_id=1&case_id=1')
    await vi.waitFor(() => expect(mocks.api.getApiCase).toHaveBeenCalledWith(1, 1, 1))
    await page.router.push('/projects/1?api_id=3')
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(3))
    pending.resolve({ data: { ...savedCase(1), id: 1 } })
    await settle()
    expect(page.state().activeTab).toMatchObject({ type: 'api', rawId: 3 })
    expect(page.router.currentRoute.value.query).toEqual({ api_id: '3' })
    expect(page.state().openTabs.some(tab => tab.type === 'api_case')).toBe(false)
  })

  it.each(['new', 'close-all'])('cancels a pending case selection when choosing %s', async action => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage('/projects/1?projectName=testProject')
    await page.click('[data-node="api_1"]')
    const pending = deferred()
    mocks.api.getApiCase.mockReturnValueOnce(pending.promise)
    await page.click('[data-node="api_case_1"]')
    if (action === 'new') page.state().openNewTab(1)
    else page.state().closeAllTabs()
    await vi.waitFor(() => expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject' }))
    pending.resolve({ data: { ...savedCase(1), id: 1 } })
    await settle()
    expect(page.router.currentRoute.value.query).toEqual({ projectName: 'testProject' })
    expect(page.state().openTabs.some(tab => tab.type === 'api_case')).toBe(false)
    if (action === 'new') expect(page.state().activeTab?.isNew).toBe(true)
    else expect(page.state().activeTab).toBeNull()
  })
})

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
    expect(mocks.api.createApiCase.mock.calls[0][2].request).toHaveProperty('assertions')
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

  it('blocks saving another case from an existing case', async () => {
    tree[0].children[0].children.push(savedCase(9))
    const page = await mountPage()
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

it('retains pre-script assertion failures even when no HTTP request was sent', async () => {
  const page = await mountPage('/projects/1?api_id=1')
  const result = { success: false, response: null, error: null, verdict: 'failed',
    assertions: [{ type: 'python', name: '前置检查', passed: false, message: '断言失败' }],
    scripts: [{ phase: 'pre', status: 'completed', logs: [] }] }
  mocks.api.testApi.mockResolvedValue({ data: result })
  await page.state().sendRequest(); await settle()
  expect(page.state().activeTab.responseData.statusCode).toBe(0)
  expect(page.state().activeTab.responseData.info.assertions[0].passed).toBe(false)
  expect(page.state().activeTab.responseData.info.scripts[0].phase).toBe('pre')
})

describe('database-backed API folder ordering', () => {
  const folder = (id, parentId = null, children = []) => ({
    id: `folder_${id}`, raw_id: id, type: 'folder', folder_type: 'api', project_id: 1,
    name: `目录 ${id}`, parent_id: parentId, sort_order: 0, children,
  })
  const rootIds = page => page.state().treeData.map(node => node.raw_id)
  const childIds = page => page.state().treeData.find(node => node.raw_id === 1).children.map(node => node.id)
  const find = (nodes, id) => {
    for (const data of nodes) {
      if (data.type === 'folder' && data.raw_id === id) return data
      const match = find(data.children || [], id)
      if (match) return match
    }
  }
  // Reproduce ElTree's public event order and its mutation of the supplied data.
  const beginDrop = (page, sourceId, targetId, type = 'before') => {
    const state = page.state()
    const source = find(state.treeData, sourceId)
    const target = find(state.treeData, targetId)
    const siblings = source.parent_id == null ? state.treeData : find(state.treeData, source.parent_id).children
    const parent = { childNodes: siblings.map(data => ({ data })) }
    const draggingNode = { data: source, parent }
    const dropNode = { data: target, parent }
    state.handleFolderDragStart(draggingNode)
    siblings.splice(siblings.indexOf(source), 1)
    siblings.splice(siblings.indexOf(target) + (type === 'after' ? 1 : 0), 0, source)
    parent.childNodes = siblings.map(data => ({ data, parent }))
    draggingNode.parent = null
    state.handleFolderDragEnd(draggingNode, dropNode, type)
    return { draggingNode, dropNode, finish: () => state.handleFolderDrop(draggingNode, dropNode, type) }
  }

  beforeEach(() => {
    tree = [
      folder(1, null, [folder(11, 1, [{ ...sourceApi(), folder_id: 11 }]), folder(12, 1),
        { ...sourceApi(), id: 'api_2', raw_id: 2 }]),
      folder(2), folder(3),
      { ...folder(0), id: 'folder_uncategorized', is_virtual: true, name: '未分类', children: [sourceApi()] },
    ]
  })

  it('only allows real folders to be reordered before or after siblings', async () => {
    const page = await mountPage()
    const state = page.state()
    const root = { data: find(state.treeData, 1) }
    const sibling = { data: find(state.treeData, 2) }
    const child = { data: find(state.treeData, 11) }
    expect(state.allowFolderDrag(root)).toBe(true)
    expect(state.allowFolderDrop(root, sibling, 'prev')).toBe(true)
    expect(state.allowFolderDrop(root, sibling, 'next')).toBe(true)
    expect(state.allowFolderDrop(root, sibling, 'inner')).toBe(false)
    expect(state.allowFolderDrop(root, child, 'prev')).toBe(false)
    expect(state.allowFolderDrop(root, root, 'next')).toBe(false)
    for (const data of [sourceApi(), savedCase(), tree[3], { ...folder(4), raw_id: '4' }]) {
      expect(state.allowFolderDrag({ data })).toBe(false)
      expect(state.allowFolderDrop(root, { data }, 'prev')).toBe(false)
    }
    state.loading = true
    expect(state.allowFolderDrag(root)).toBe(false)
    expect(state.allowFolderDrop(root, sibling, 'next')).toBe(false)
  })

  it('persists all root sibling IDs in order while keeping the virtual group last', async () => {
    const page = await mountPage()
    await beginDrop(page, 3, 1).finish()
    expect(mocks.folders.reorderFolders).toHaveBeenCalledExactlyOnceWith(1,
      { type: 'api', parent_id: null, folder_ids: [3, 1, 2] })
    expect(rootIds(page)).toEqual([3, 1, 2, 0])
    expect(page.state().treeData.slice(0, 3).map(node => node.sort_order)).toEqual([0, 1, 2])
    expect(mocks.message.success).toHaveBeenCalledWith('目录顺序已保存')
    expect(page.state().savingFolderOrder).toBe(false)
  })

  it('saves only sibling folders under the correct parent and preserves API and case children', async () => {
    tree[0].children[0].children[0].children.push(savedCase())
    const page = await mountPage()
    await beginDrop(page, 12, 11).finish()
    expect(mocks.folders.reorderFolders).toHaveBeenCalledExactlyOnceWith(1,
      { type: 'api', parent_id: 1, folder_ids: [12, 11] })
    expect(childIds(page)).toEqual(['folder_12', 'folder_11', 'api_2'])
    expect(find(page.state().treeData, 11).children[0].children[0].type).toBe('api_case')
    expect(rootIds(page)).toEqual([1, 2, 3, 0])
  })

  it('does not save a no-op or a cancelled drag', async () => {
    const page = await mountPage()
    await beginDrop(page, 2, 3).finish()
    expect(mocks.folders.reorderFolders).not.toHaveBeenCalled()
    expect(rootIds(page)).toEqual([1, 2, 3, 0])
    expect(page.state().savingFolderOrder).toBe(false)
    const source = { data: find(page.state().treeData, 3) }
    const target = { data: find(page.state().treeData, 1) }
    page.state().handleFolderDragStart(source)
    page.state().handleFolderDragEnd(source, null, 'none')
    await page.state().handleFolderDrop(source, target, 'before')
    expect(mocks.folders.reorderFolders).not.toHaveBeenCalled()
    expect(mocks.message.success).not.toHaveBeenCalled()
  })

  it('rejects an incomplete sibling list without saving partial order', async () => {
    const page = await mountPage()
    const drop = beginDrop(page, 3, 1)
    drop.dropNode.parent.childNodes = drop.dropNode.parent.childNodes.filter(node => node.data.raw_id !== 2)
    await drop.finish()
    expect(mocks.folders.reorderFolders).not.toHaveBeenCalled()
    expect(rootIds(page)).toEqual([1, 2, 3, 0])
  })

  it('locks dragging until the write completes and defers refresh to the saved order', async () => {
    const page = await mountPage()
    const pending = deferred()
    mocks.folders.reorderFolders.mockReturnValueOnce(pending.promise)
    const saving = beginDrop(page, 3, 1).finish()
    await settle()
    const state = page.state()
    expect(state.savingFolderOrder).toBe(true)
    expect(state.allowFolderDrag({ data: find(state.treeData, 2) })).toBe(false)
    expect(page.container.querySelector('.tree-container').getAttribute('aria-busy')).toBe('true')
    mocks.folders.getFolderTree.mockClear()
    expect(await state.loadTree()).toBe(false)
    expect(mocks.folders.getFolderTree).not.toHaveBeenCalled()
    tree = [tree[2], tree[0], tree[1], tree[3]]
    pending.resolve({ code: 0 })
    await saving; await settle()
    expect(state.savingFolderOrder).toBe(false)
    expect(state.allowFolderDrag({ data: find(state.treeData, 2) })).toBe(true)
    expect(mocks.folders.getFolderTree).toHaveBeenCalledExactlyOnceWith(1)
    expect(rootIds(page)).toEqual([3, 1, 2, 0])
  })

  it('restores the original order after a failed write and allows retry', async () => {
    const page = await mountPage()
    mocks.folders.reorderFolders.mockRejectedValueOnce(new Error('Database unavailable'))
    await beginDrop(page, 3, 1).finish()
    expect(rootIds(page)).toEqual([1, 2, 3, 0])
    expect(mocks.message.error).toHaveBeenCalledWith('目录排序保存失败，已恢复原顺序，请重试')
    expect(mocks.message.success).not.toHaveBeenCalled()
    expect(page.state().savingFolderOrder).toBe(false)
    await beginDrop(page, 2, 3, 'after').finish()
    expect(mocks.folders.reorderFolders).toHaveBeenLastCalledWith(1,
      { type: 'api', parent_id: null, folder_ids: [1, 3, 2] })
    expect(rootIds(page)).toEqual([1, 3, 2, 0])
  })

  it('reloads the database tree after a sibling conflict instead of hiding concurrent additions', async () => {
    const page = await mountPage()
    tree.unshift(folder(4))
    mocks.folders.reorderFolders.mockRejectedValueOnce({ response: { status: 409 } })
    mocks.folders.getFolderTree.mockClear()
    await beginDrop(page, 3, 1).finish()
    expect(mocks.folders.getFolderTree).toHaveBeenCalledExactlyOnceWith(1)
    expect(rootIds(page)).toEqual([4, 1, 2, 3, 0])
    expect(mocks.message.warning).toHaveBeenCalledWith('目录已发生变化，已刷新，请重新排序')
    expect(mocks.message.success).not.toHaveBeenCalled()
    expect(page.state().savingFolderOrder).toBe(false)
  })

  it.each(['resolve', 'reject'])('does not notify a disposed page when a pending write %ss', async outcome => {
    const page = await mountPage()
    const pending = deferred()
    mocks.folders.reorderFolders.mockReturnValueOnce(pending.promise)
    const saving = beginDrop(page, 3, 1).finish()
    await settle()
    page.unmount()
    pending[outcome](outcome === 'resolve' ? { code: 0 } : new Error('Late failure'))
    await saving; await settle()
    expect(mocks.message.success).not.toHaveBeenCalled()
    expect(mocks.message.error).not.toHaveBeenCalled()
  })

  it('uses actual ElTree drag events and preserves expanded and selected descendants after save and refresh', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    const state = page.state()
    state.treeRef.getNode('folder_1').expand()
    state.treeRef.getNode('folder_11').expand()
    state.treeRef.setCurrentKey('folder_11')
    await settle()
    mocks.folders.reorderFolders.mockImplementationOnce(async () => {
      tree = [tree[1], tree[2], tree[0], tree[3]]
      return { code: 0 }
    })
    const source = page.container.querySelector('[data-key="folder_1"]')
    const target = page.container.querySelector('[data-key="folder_3"]')
    const content = target.querySelector('.el-tree-node__content')
    const bounds = vi.spyOn(content, 'getBoundingClientRect').mockReturnValue({
      top: 100, bottom: 132, left: 0, right: 300, width: 300, height: 32, x: 0, y: 100,
    })
    const dataTransfer = { setData: vi.fn(), effectAllowed: '', dropEffect: '' }
    const dispatch = (element, type, clientY = 131) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientY })
      Object.defineProperty(event, 'dataTransfer', { value: dataTransfer })
      element.dispatchEvent(event)
    }
    try {
      dispatch(source, 'dragstart')
      dispatch(target, 'dragover')
      dispatch(target, 'drop')
      dispatch(source, 'dragend')
      await settle()
    } finally { bounds.mockRestore() }
    expect(dataTransfer.setData).toHaveBeenCalled()
    expect(mocks.folders.reorderFolders).toHaveBeenCalledExactlyOnceWith(1,
      { type: 'api', parent_id: null, folder_ids: [2, 3, 1] })
    expect(rootIds(page)).toEqual([2, 3, 1, 0])
    expect(state.treeRef.getNode('folder_1').expanded).toBe(true)
    expect(state.treeRef.getNode('folder_11').expanded).toBe(true)
    expect(state.treeRef.getCurrentKey()).toBe('folder_11')
    await state.loadTree(); await settle()
    expect(rootIds(page)).toEqual([2, 3, 1, 0])
    expect(state.treeRef.getNode('folder_1').expanded).toBe(true)
    expect(state.treeRef.getNode('folder_11').expanded).toBe(true)
    expect(state.treeRef.getCurrentKey()).toBe('folder_11')
  })
})
