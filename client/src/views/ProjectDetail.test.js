// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: Object.fromEntries(['getApis', 'createApi', 'updateApi', 'deleteApi', 'getApiCategories', 'testApi',
    'getApiCase', 'createApiCase', 'updateApiCase', 'deleteApiCase', 'testApiCase', 'testApiDraft'].map(key => [key, vi.fn()])),
  folders: Object.fromEntries(['getFolderTree', 'createFolder', 'updateFolder', 'reorderFolders', 'moveTreeNode', 'deleteFolder', 'initProjectFolders'].map(key => [key, vi.fn()])),
  message: { info: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn() },
  projectContext: vi.fn(), settings: vi.fn(), environments: vi.fn(), prefixes: vi.fn(),
  confirm: vi.fn(), setCurrentKey: vi.fn(), expand: vi.fn(), resetEditors: vi.fn(), flushEditors: vi.fn(),
}))
vi.mock('../api/api', () => mocks.api)
vi.mock('../api/folder', () => mocks.folders)
vi.mock('../api/envVariable', () => ({ getEnvironments: mocks.environments, getPrefixUrls: mocks.prefixes }))
vi.mock('../api/project', () => ({ getProjectContext: mocks.projectContext, getProjectSettings: mocks.settings }))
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
    props.tabs.map(tab => h('button', { 'data-tab': `${tab.type}_${tab.rawId}`, 'data-saving': String(tab.saving === true),
      'data-modified': String(tab.modified), onClick: () => emit('select', tab.id) }, tab.name))) } }
})
vi.mock('../components/ApiDetailPanel.vue', async () => {
  const { h } = await import('vue')
  return { default: {
    props: ['editableApi', 'isCase', 'isNew', 'caseBreadcrumbs'], emits: ['save-as-case', 'send', 'save'],
    setup(props, { emit, expose }) {
      expose({ resetEditors: mocks.resetEditors, flushEditors: () => mocks.flushEditors(props.editableApi) })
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
  mocks.setCurrentKey.mockReset(); mocks.expand.mockReset(); mocks.resetEditors.mockReset(); mocks.flushEditors.mockReset()
  mocks.settings.mockReset().mockRejectedValue(new Error('Owner-only settings must not be read by the API workspace'))
  mocks.projectContext.mockReset().mockResolvedValue({ data: { can_manage_settings: false, default_environment_id: null } })
  mocks.environments.mockReset().mockResolvedValue({ data: [] })
  mocks.prefixes.mockReset().mockResolvedValue({ data: [] })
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

describe('request Body validation and variable placeholders', () => {
  it.each(['api', 'api_case', 'draft'])('blocks old Body sends and saves for invalid %s drafts, including shortcuts', async kind => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    if (kind === 'draft') {
      page.state().openNewTab(1, { name: '新接口', base_url: 'https://example.test', path: '/users', body: { old: true } })
      await settle()
    } else await page.click(`[data-node="${kind}_1"]`)
    const originalBody = JSON.parse(JSON.stringify(page.state().activeTab.editableApi.body))
    mocks.flushEditors.mockImplementation(editable => {
      editable._bodyDraftState = { text: '{"id":{{user_id}},}', mode: 'json', baseline: structuredClone(originalBody) }
      editable._requestBodyValid = false
      return false
    })
    await page.click('[data-send]')
    await page.state().saveApiChanges()
    for (const key of ['s', 'Enter']) {
      window.dispatchEvent(new KeyboardEvent('keydown', { key, metaKey: true, cancelable: true }))
      await settle()
    }
    expect(mocks.api.testApi).not.toHaveBeenCalled()
    expect(mocks.api.testApiCase).not.toHaveBeenCalled()
    expect(mocks.api.testApiDraft).not.toHaveBeenCalled()
    expect(mocks.api.createApi).not.toHaveBeenCalled()
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    expect(mocks.api.updateApiCase).not.toHaveBeenCalled()
    expect(page.state().saveFolderDialogVisible).toBe(false)
    expect(page.state().activeTab.editableApi.body).toEqual(originalBody)
    expect(page.state().activeTab.modified).toBe(true)
    expect(mocks.message.warning).toHaveBeenCalledWith(expect.stringContaining('请求体的 JSON 格式'))
  })

  it.each([
    ['"{{payload}}"', '{{payload}}'],
    ['{{payload}}', '{{payload}}'],
    ['{"id":{{user_id}},"data":[{{payload}},true]}', { id: '{{user_id}}', data: ['{{payload}}', true] }],
  ])('flushes current template JSON %s before a click send without resolving references or submitting UI state', async (text, body) => {
    const page = await mountPage('/projects/1?api_id=1')
    const editable = page.state().activeTab.editableApi
    editable.path = '{{base_url}}/users/{{ user_id }}'
    editable.headers = { Authorization: 'Bearer {{token}}' }
    editable.pre_script = { language: 'python', code: 'ctx.variables.set("payload", {"id": 7})' }
    mocks.flushEditors.mockImplementation(draft => {
      draft._bodyDraftState = { text, mode: 'json', baseline: JSON.parse(JSON.stringify(draft.body)) }
      draft._requestBodyValid = false
      return true
    })
    await page.click('[data-send]')
    const payload = mocks.api.testApi.mock.calls[0][2]
    expect(payload).toMatchObject({ path: '{{base_url}}/users/{{ user_id }}', headers: { Authorization: 'Bearer {{token}}' }, body })
    expect(Object.keys(payload).some(key => key.startsWith('_'))).toBe(false)
    expect(editable._bodyDraftState).toBeUndefined()
    expect(editable._requestBodyValid).toBeUndefined()
  })

  it.each(['api_case', 'draft'])('sends bare JSON value references from a %s editor through the shared gate', async kind => {
    tree[0].children[0].children.push(savedCase(1))
    const page = await mountPage()
    if (kind === 'draft') {
      page.state().openNewTab(1, { name: '新接口', base_url: 'https://example.test', path: '/users', body: {} })
      await settle()
    } else await page.click('[data-node="api_case_1"]')
    mocks.flushEditors.mockImplementation(editable => {
      editable._bodyDraftState = { text: '{"id":{{user_id}}}', mode: 'json', baseline: JSON.parse(JSON.stringify(editable.body)) }
      return true
    })
    await page.click('[data-send]')
    const call = (kind === 'draft' ? mocks.api.testApiDraft : mocks.api.testApiCase).mock.calls[0]
    expect(kind === 'draft' ? call[1].body : call[3].request.body).toEqual({ id: '{{user_id}}' })
    expect(mocks.message.warning).not.toHaveBeenCalled()
  })

  it('validates and commits a source tab draft when saving it as a case from another tab', async () => {
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3, name: '另一个接口' })
    const page = await mountPage('/projects/1?api_id=1')
    const source = page.state().activeTab
    await page.click('[data-save-as-case]')
    source.editableApi._bodyDraftState = { text: '{"id":{{user_id}}}', mode: 'json', baseline: JSON.parse(JSON.stringify(source.editableApi.body)) }
    await page.click('[data-node="api_3"]')
    await page.state().confirmSaveAsCase()
    const payload = mocks.api.createApiCase.mock.calls[0][2]
    expect(payload.request.body).toEqual({ id: '{{user_id}}' })
    expect(Object.keys(payload.request).some(key => key.startsWith('_'))).toBe(false)
    expect(source.editableApi._bodyDraftState).toBeUndefined()
  })
})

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

describe('field descriptions and saving state on resource tabs', () => {
  function installNoteStorage() {
    const descriptions = { params: { page: '页码' }, headers: { Accept: '响应格式' }, body: { name: '姓名' } }
    const api = tree[0].children[0]
    Object.assign(api, { description: '原说明', field_descriptions: structuredClone(descriptions) })
    const apiCase = { ...savedCase(1), description: '原说明', field_descriptions: structuredClone(descriptions) }
    api.children.push(apiCase)
    mocks.api.getApiCase.mockImplementation(async () => ({ data: structuredClone(apiCase) }))
    mocks.api.updateApi.mockImplementation(async (_project, _id, payload) => {
      Object.assign(api, structuredClone(payload)); return { data: structuredClone(api) }
    })
    mocks.api.updateApiCase.mockImplementation(async (_project, _apiId, _id, payload) => {
      Object.assign(apiCase, { name: payload.name, description: payload.description,
        field_descriptions: structuredClone(payload.field_descriptions), request: { ...apiCase.request, ...payload.request } })
      return { data: structuredClone(apiCase) }
    })
    return { api, apiCase }
  }

  it.each(['api', 'api_case'])('marks all %s notes dirty, restores on revert and persists on save', async type => {
    installNoteStorage()
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab
    for (const [group, key] of [['params', 'page'], ['headers', 'Accept'], ['body', 'name'], ['description', null]]) {
      const value = key ? resource.editableApi.field_descriptions[group][key] : resource.editableApi.description
      if (key) resource.editableApi.field_descriptions[group][key] = '新的说明'
      else resource.editableApi.description = '新的说明'
      await settle()
      expect(resource.modified).toBe(true)
      expect(page.container.querySelector(`[data-tab="${type}_1"]`).dataset.modified).toBe('true')
      if (key) resource.editableApi.field_descriptions[group][key] = value
      else resource.editableApi.description = value
      await settle()
      expect(resource.modified).toBe(false)
    }
    resource.editableApi.field_descriptions.headers.Accept = '保存后的说明'
    await page.state().saveApiChanges(); await settle()
    expect(resource.modified).toBe(false)
    const save = type === 'api' ? mocks.api.updateApi : mocks.api.updateApiCase
    const payload = save.mock.calls.at(-1)[type === 'api' ? 2 : 3]
    expect(payload.field_descriptions.headers.Accept).toBe('保存后的说明')
    expect(payload.request || payload.params).not.toHaveProperty('field_descriptions')
    page.state().closeTab(resource.id); await settle()
    await page.click(`[data-node="${type}_1"]`)
    expect(page.state().activeTab.editableApi.field_descriptions.headers.Accept).toBe('保存后的说明')
    expect(page.state().activeTab.modified).toBe(false)
  })

  it('copies field descriptions into an independent draft', async () => {
    const { api } = installNoteStorage()
    const page = await mountPage('/projects/1?api_id=1')
    page.state().copyApi(api); await settle()
    const draft = page.state().activeTab
    expect(draft.isNew).toBe(true)
    expect(draft.editableApi.field_descriptions).toEqual(api.field_descriptions)
    draft.editableApi.field_descriptions.params.page = '副本的说明'
    expect(api.field_descriptions.params.page).toBe('页码')
  })

  it('clears the modification marker when descriptions are restored in a different key order', async () => {
    const { api } = installNoteStorage()
    api.params = { first: 1, second: 2 }
    api.field_descriptions.params = { second: '第二项', first: '第一项' }
    const page = await mountPage('/projects/1?api_id=1')
    const resource = page.state().activeTab
    resource.editableApi.field_descriptions.params = { first: '更改', second: '第二项' }
    await settle()
    expect(resource.modified).toBe(true)
    resource.editableApi.field_descriptions.params = { first: '第一项', second: '第二项' }
    await settle()
    expect(resource.modified).toBe(false)
  })

  it.each(['api', 'api_case'])('keeps Command+S loading on the saved %s tab and retains edits made during saving', async type => {
    installNoteStorage()
    tree[0].children.push({ ...sourceApi(), id: 'api_3', raw_id: 3, name: '另一接口' })
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab
    const pending = deferred(), save = type === 'api' ? mocks.api.updateApi : mocks.api.updateApiCase
    const persist = save.getMockImplementation()
    save.mockImplementationOnce((...args) => pending.promise.then(() => persist(...args)))
    resource.editableApi.field_descriptions.params.page = '提交的说明'
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', metaKey: true, cancelable: true }))
    await settle()
    expect(resource.saving).toBe(true)
    expect(page.container.querySelector(`[data-tab="${type}_1"]`).dataset.saving).toBe('true')
    resource.editableApi.field_descriptions.params.page = '保存期间的新说明'
    await page.click('[data-node="api_3"]')
    expect(page.state().activeTab.saving).toBe(false)
    expect(resource.saving).toBe(true)
    pending.resolve()
    await vi.waitFor(() => expect(resource.saving).toBe(false))
    await settle()
    expect(resource.modified).toBe(true)
    expect(resource.editableApi.field_descriptions.params.page).toBe('保存期间的新说明')
    expect(resource._snapshot.field_descriptions.params.page).toBe('提交的说明')
  })

  it.each(['api', 'api_case'])('clears %s loading but retains the modification marker after a failed save', async type => {
    installNoteStorage()
    const page = await mountPage()
    await page.click(`[data-node="${type}_1"]`)
    const resource = page.state().activeTab, pending = deferred()
    const save = type === 'api' ? mocks.api.updateApi : mocks.api.updateApiCase
    save.mockReturnValueOnce(pending.promise)
    resource.editableApi.field_descriptions.body.name = '未保存的说明'
    const log = vi.spyOn(console, 'error').mockImplementation(() => {})
    try {
      const saving = page.state().saveApiChanges(); await settle()
      expect(resource.saving).toBe(true)
      pending.reject(new Error('save failed')); await saving; await settle()
      expect(resource.saving).toBe(false)
      expect(resource.modified).toBe(true)
      expect(resource.editableApi.field_descriptions.body.name).toBe('未保存的说明')
    } finally { log.mockRestore() }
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
    expect(mocks.api.testApiCase).toHaveBeenCalledWith(1, 1, 1, { request: {}, environment_id: null }, { includeRequestSnapshot: true })
    expect(mocks.message.info).not.toHaveBeenCalled()
    page.state().activeTab.editableApi.params = { page: 2 }
    await page.click('[data-send]')
    expect(mocks.api.testApiCase.mock.calls[1][3]).toEqual({ request: { params: { page: 2 } }, environment_id: null })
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

describe('persistent directory, API and API-case drag and drop', () => {
  const folder = (id, parentId = null, children = []) => ({
    id: `folder_${id}`, raw_id: id, type: 'folder', folder_type: 'api', project_id: 1,
    name: `目录 ${id}`, parent_id: parentId, sort_order: 0, children,
  })
  const api = (id, folderId, cases = []) => ({ ...sourceApi(), id: `api_${id}`, raw_id: id,
    name: `接口 ${id}`, folder_id: folderId, children: cases.map(caseId => ({ ...savedCase(caseId), api_id: id, folder_id: folderId })) })
  const find = (nodes, key) => {
    for (const data of nodes) {
      if (data.id === key) return data
      const found = find(data.children || [], key)
      if (found) return found
    }
  }
  const node = (page, key) => ({ data: find(page.state().treeData, key) })
  const ids = (page, parentKey) => (parentKey ? find(page.state().treeData, parentKey).children : page.state().treeData).map(data => data.id)
  const payload = (kind, id, targetKind, targetId, position = 'inner') => ({ kind, id, target_kind: targetKind, target_id: targetId, position })
  const committed = mutate => mocks.folders.moveTreeNode.mockImplementationOnce(async () => {
    mutate()
    return { code: 0, data: { changed: true } }
  })

  // Exercise Element Plus' own allow-drop checks, insertion and event ordering.
  const drag = async (page, sourceKey, targetKey, position = 'inner', priorTargetKey = null, release = null) => {
    const expand = nodes => nodes.forEach(data => { page.state().treeRef.getNode(data._node_key)?.expand(); expand(data.children || []) })
    expand(page.state().treeData)
    await settle()
    const source = page.container.querySelector(`[data-key="${find(page.state().treeData, sourceKey)._node_key}"]`)
    const target = page.container.querySelector(`[data-key="${find(page.state().treeData, targetKey)._node_key}"]`)
    expect(source, `drag source ${sourceKey}`).not.toBeNull()
    expect(target, `drop target ${targetKey}`).not.toBeNull()
    const dataTransfer = { setData: vi.fn(), effectAllowed: '', dropEffect: '' }
    const dispatch = (element, type, y) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientY: y })
      Object.defineProperty(event, 'dataTransfer', { value: dataTransfer })
      element.dispatchEvent(event)
    }
    const hover = (element, y) => {
      const bounds = vi.spyOn(element.querySelector('.el-tree-node__content'), 'getBoundingClientRect').mockReturnValue({
        top: 100, bottom: 132, left: 0, right: 300, width: 300, height: 32, x: 0, y: 100,
      })
      try { dispatch(element, 'dragover', y) } finally { bounds.mockRestore() }
    }
    dispatch(source, 'dragstart', 116)
    if (priorTargetKey) hover(page.container.querySelector(`[data-key="${find(page.state().treeData, priorTargetKey)._node_key}"]`), 101)
    const y = position === 'before' ? 101 : position === 'after' ? 131 : 116
    hover(target, y)
    if (release === 'Escape') {
      source.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }))
      dataTransfer.dropEffect = 'none'
    } else if (release) {
      const outside = page.container.querySelector(release)
      expect(outside, `release outside tree node: ${release}`).not.toBeNull()
      dispatch(target, 'dragleave', y)
      dispatch(outside, 'dragover', 300)
      dispatch(outside, 'drop', 300)
    } else dispatch(target, 'drop', y)
    dispatch(source, 'dragend', y)
    await settle()
    return dataTransfer
  }

  beforeEach(() => {
    tree = [
      folder(1, null, [folder(11, 1, [api(1, 11, [1, 2])]), folder(12, 1), api(2, 1, [3])]),
      folder(2, null, [api(3, 2, [4])]), folder(3),
      { ...folder(0), id: 'folder_uncategorized', is_virtual: true, name: '未分类', children: [api(4, null)] },
    ]
  })

  it('allows folder nesting and cross-parent ordering but rejects cycles and virtual folders', async () => {
    const page = await mountPage(), state = page.state()
    for (const type of ['prev', 'next', 'inner']) expect(state.allowFolderDrop(node(page, 'folder_1'), node(page, 'folder_2'), type)).toBe(true)
    expect(state.allowFolderDrop(node(page, 'folder_11'), node(page, 'folder_2'), 'prev')).toBe(true)
    for (const key of ['folder_1', 'folder_11', 'folder_12', 'folder_uncategorized', 'api_1', 'api_case_1']) {
      expect(state.allowFolderDrop(node(page, 'folder_1'), node(page, key), 'inner')).toBe(false)
    }
    expect(state.allowFolderDrag(node(page, 'folder_uncategorized'))).toBe(false)
    expect(state.allowFolderDrag({ data: { ...folder(5), raw_id: '5' } })).toBe(false)
  })

  it('allows API moves across real and uncategorized folders and between other APIs', async () => {
    const page = await mountPage(), state = page.state(), source = node(page, 'api_1')
    expect(state.allowFolderDrag(source)).toBe(true)
    for (const key of ['folder_1', 'folder_2', 'folder_uncategorized']) expect(state.allowFolderDrop(source, node(page, key), 'inner')).toBe(true)
    for (const type of ['prev', 'next']) expect(state.allowFolderDrop(source, node(page, 'api_3'), type)).toBe(true)
    expect(state.allowFolderDrop(source, node(page, 'api_3'), 'inner')).toBe(false)
    expect(state.allowFolderDrop(source, node(page, 'api_case_4'), 'prev')).toBe(false)
  })

  it('allows cases only within their owning API and refuses legacy detached cases', async () => {
    const page = await mountPage(), state = page.state(), source = node(page, 'api_case_1')
    expect(state.allowFolderDrag(source)).toBe(true)
    for (const type of ['prev', 'next']) expect(state.allowFolderDrop(source, node(page, 'api_case_2'), type)).toBe(true)
    expect(state.allowFolderDrop(source, node(page, 'api_1'), 'inner')).toBe(true)
    for (const key of ['api_2', 'api_case_3', 'folder_11', 'folder_uncategorized']) {
      for (const type of ['prev', 'next', 'inner']) expect(state.allowFolderDrop(source, node(page, key), type)).toBe(false)
    }
    expect(state.allowFolderDrag({ data: { ...savedCase(), type: 'case' } })).toBe(false)
    state.loading = true
    expect(state.allowFolderDrag(source)).toBe(false)
  })

  it('persists root folder order and keeps the virtual group last after reload', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    committed(() => { tree = [tree[2], tree[0], tree[1], tree[3]] })
    await drag(page, 'folder_3', 'folder_1', 'before')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('folder', 3, 'folder', 1, 'before'))
    expect(ids(page)).toEqual(['folder_3', 'folder_1', 'folder_2', 'folder_uncategorized'])
    await page.state().loadTree(); await settle()
    expect(ids(page)).toEqual(['folder_3', 'folder_1', 'folder_2', 'folder_uncategorized'])
  })

  it('drops a folder on another folder as a child and preserves its complete subtree', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    page.state().treeRef.getNode('folder_11').expand()
    page.state().treeRef.setCurrentKey('folder_11')
    committed(() => { const source = tree.splice(0, 1)[0]; source.parent_id = 2; tree[0].children.unshift(source) })
    await drag(page, 'folder_1', 'folder_2')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('folder', 1, 'folder', 2))
    expect(ids(page, 'folder_2')).toEqual(['folder_1', 'api_3'])
    expect(find(page.state().treeData, 'folder_1').parent_id).toBe(2)
    expect(ids(page, 'api_1')).toEqual(['api_case_1', 'api_case_2'])
    expect(page.state().treeRef.getNode('folder_11').expanded).toBe(true)
    expect(page.state().treeRef.getCurrentKey()).toBe('folder_11')
  })

  it('moves a nested folder back to the root by dropping before a root folder', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    committed(() => { const child = tree[0].children.splice(1, 1)[0]; child.parent_id = null; tree.splice(1, 0, child) })
    await drag(page, 'folder_12', 'folder_2', 'before')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('folder', 12, 'folder', 2, 'before'))
    expect(ids(page)).toEqual(['folder_1', 'folder_12', 'folder_2', 'folder_3', 'folder_uncategorized'])
    expect(ids(page, 'folder_1')).toEqual(['folder_11', 'api_2'])
    expect(find(page.state().treeData, 'folder_12').parent_id).toBeNull()
  })

  it('moves an API and its cases to another folder without saving unrelated request drafts', async () => {
    const page = await mountPage('/projects/1?api_id=1', { realTree: true })
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(1))
    const opened = page.state().activeTab
    opened.editableApi.body = { unsaved: 'kept' }
    committed(() => {
      const source = tree[0].children[0].children.pop()
      source.folder_id = 2
      source.children.forEach(item => { item.folder_id = 2 })
      tree[1].children.push(source)
    })
    await drag(page, 'api_1', 'folder_2')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('api', 1, 'folder', 2))
    expect(ids(page, 'folder_2')).toEqual(['api_3', 'api_1'])
    expect(ids(page, 'api_1')).toEqual(['api_case_1', 'api_case_2'])
    expect(page.state().activeTab).toBe(opened)
    expect(opened.editableApi.body).toEqual({ unsaved: 'kept' })
    expect(opened.folderId).toBe(2)
    expect(opened._snapshotFolderId).toBe(2)
    expect(opened.modified).toBe(true)
    expect(mocks.api.updateApi).not.toHaveBeenCalled()
    await page.state().saveApiChanges()
    expect(mocks.api.updateApi).toHaveBeenCalledWith(1, 1, expect.objectContaining({ folder_id: 2, body: { unsaved: 'kept' } }))
  })

  it('persists cross-folder API order by dropping before another API', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    committed(() => { const source = tree[0].children[0].children.pop(); source.folder_id = 2; tree[1].children.unshift(source) })
    await drag(page, 'api_1', 'api_3', 'before')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('api', 1, 'api', 3, 'before'))
    expect(ids(page, 'folder_2')).toEqual(['api_1', 'api_3'])
    expect(find(page.state().treeData, 'api_1').folder_id).toBe(2)
  })

  it('supports moving an API into the virtual uncategorized folder', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    committed(() => { const source = tree[0].children[0].children.pop(); source.folder_id = null; tree[3].children.push(source) })
    await drag(page, 'api_1', 'folder_uncategorized')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('api', 1, 'folder', null))
    expect(ids(page, 'folder_uncategorized')).toEqual(['api_4', 'api_1'])
    expect(find(page.state().treeData, 'api_1').folder_id).toBeNull()
  })

  it('persists API-case order only within the same owning API', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    committed(() => { tree[0].children[0].children[0].children.reverse() })
    await drag(page, 'api_case_2', 'api_case_1', 'before')
    expect(mocks.folders.moveTreeNode).toHaveBeenCalledExactlyOnceWith(1, payload('api_case', 2, 'api_case', 1, 'before'))
    expect(ids(page, 'api_1')).toEqual(['api_case_2', 'api_case_1'])
    await page.state().loadTree(); await settle()
    expect(ids(page, 'api_1')).toEqual(['api_case_2', 'api_case_1'])
    expect(find(page.state().treeData, 'api_case_2').api_id).toBe(1)
  })

  it.each(['api_2', 'api_case_3', 'folder_2'])('leaves a case untouched when released on %s after hovering over a valid sibling', async target => {
    const page = await mountPage('/projects/1', { realTree: true })
    const original = JSON.stringify(page.state().treeData)
    await drag(page, 'api_case_2', target, 'inner', 'api_case_1')
    expect(mocks.folders.moveTreeNode).not.toHaveBeenCalled()
    expect(mocks.folders.reorderFolders).not.toHaveBeenCalled()
    expect(JSON.stringify(page.state().treeData)).toBe(original)
    expect(mocks.api.updateApiCase).not.toHaveBeenCalled()
  })

  it.each(['.tree-container', '[data-is-case]', 'Escape'])('cancels a case drag on %s after a valid sibling hover without using the stale drop target', async release => {
    const page = await mountPage('/projects/1?api_id=1', { realTree: true })
    await vi.waitFor(() => expect(page.state().activeTab?.rawId).toBe(1))
    const original = JSON.stringify(page.state().treeData)
    const originalServer = JSON.stringify(tree)
    await drag(page, 'api_case_2', 'api_case_1', 'before', null, release)
    expect(mocks.folders.moveTreeNode).not.toHaveBeenCalled()
    expect(mocks.folders.reorderFolders).not.toHaveBeenCalled()
    expect(mocks.api.updateApiCase).not.toHaveBeenCalled()
    expect(JSON.stringify(page.state().treeData)).toBe(original)
    expect(JSON.stringify(tree)).toBe(originalServer)
  })

  it('does not persist a cancelled drag', async () => {
    const page = await mountPage(), source = node(page, 'folder_3')
    const original = JSON.stringify(page.state().treeData)
    page.state().handleFolderDragStart(source)
    page.state().handleFolderDragEnd(source, null, 'none')
    await page.state().handleFolderDrop(source, node(page, 'folder_1'), 'before')
    expect(mocks.folders.moveTreeNode).not.toHaveBeenCalled()
    expect(JSON.stringify(page.state().treeData)).toBe(original)
  })

  it('locks dragging and waits for the write before a queued authoritative refresh', async () => {
    const page = await mountPage('/projects/1', { realTree: true }), pending = deferred()
    mocks.folders.moveTreeNode.mockReturnValueOnce(pending.promise)
    await drag(page, 'folder_3', 'folder_1', 'before')
    expect(page.state().savingFolderOrder).toBe(true)
    expect(page.state().allowFolderDrag(node(page, 'api_1'))).toBe(false)
    expect(page.container.querySelector('.tree-container').getAttribute('aria-busy')).toBe('true')
    mocks.folders.getFolderTree.mockClear()
    expect(await page.state().loadTree()).toBe(false)
    expect(mocks.folders.getFolderTree).not.toHaveBeenCalled()
    tree = [tree[2], tree[0], tree[1], tree[3]]
    pending.resolve({ code: 0, data: { changed: true } })
    await settle()
    expect(page.state().savingFolderOrder).toBe(false)
    expect(ids(page)).toEqual(['folder_3', 'folder_1', 'folder_2', 'folder_uncategorized'])
    expect(mocks.folders.getFolderTree).toHaveBeenCalledExactlyOnceWith(1)
  })

  it('restores the whole subtree on a failed cross-parent move and permits a retry', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    const original = JSON.stringify(page.state().treeData)
    mocks.folders.moveTreeNode.mockRejectedValueOnce(new Error('Database unavailable'))
    await drag(page, 'folder_1', 'folder_2')
    expect(JSON.stringify(page.state().treeData)).toBe(original)
    expect(mocks.message.error).toHaveBeenCalled()
    expect(mocks.message.success).not.toHaveBeenCalled()
    expect(page.state().savingFolderOrder).toBe(false)
    committed(() => { const source = tree.splice(0, 1)[0]; source.parent_id = 2; tree[0].children.unshift(source) })
    await drag(page, 'folder_1', 'folder_2')
    expect(ids(page, 'folder_2')).toEqual(['folder_1', 'api_3'])
  })

  it('reloads authoritative state for a server-side no-op instead of keeping an optimistic move', async () => {
    const page = await mountPage('/projects/1', { realTree: true })
    const original = JSON.stringify(page.state().treeData)
    mocks.folders.moveTreeNode.mockResolvedValueOnce({ code: 0, data: { changed: false } })
    await drag(page, 'folder_1', 'folder_2')
    expect(JSON.stringify(page.state().treeData)).toBe(original)
    expect(mocks.message.success).not.toHaveBeenCalled()
  })

  it.each(['resolve', 'reject'])('does not notify a disposed page when a pending move %ss', async outcome => {
    const page = await mountPage('/projects/1', { realTree: true }), pending = deferred()
    mocks.folders.moveTreeNode.mockReturnValueOnce(pending.promise)
    await drag(page, 'folder_3', 'folder_1', 'before')
    page.unmount()
    pending[outcome](outcome === 'resolve' ? { code: 0, data: { changed: true } } : new Error('Late failure'))
    await settle()
    expect(mocks.message.success).not.toHaveBeenCalled()
    expect(mocks.message.error).not.toHaveBeenCalled()
  })
})


describe('project execution environment defaults', () => {
  it('loads member-readable context without owner settings and keeps explicit no-environment selection', async () => {
    mocks.projectContext.mockResolvedValue({ data: { can_manage_settings: false, default_environment_id: 7 } })
    mocks.environments.mockResolvedValue({ data: [{ id: 7, name: '测试环境' }] })
    const page = await mountPage()
    expect(mocks.projectContext).toHaveBeenCalledWith(1)
    expect(mocks.settings).not.toHaveBeenCalled()
    expect(page.state().currentEnvId).toBe(7)
    expect(mocks.prefixes).toHaveBeenCalledWith(1, 7)
    await page.click('[data-node="api_1"]')
    await page.click('[data-send]')
    expect(mocks.api.testApi.mock.calls[0][2].environment_id).toBe(7)
    page.state().handleSwitchEnv(null)
    await page.click('[data-send]')
    expect(mocks.api.testApi.mock.calls[1][2].environment_id).toBeNull()
  })

  it('does not overwrite an explicit environment choice with a delayed default', async () => {
    const pending = deferred()
    mocks.projectContext.mockReturnValue(pending.promise)
    mocks.environments.mockResolvedValue({ data: [{ id: 7, name: '测试环境' }] })
    const page = await mountPage()
    page.state().handleSwitchEnv(null)
    pending.resolve({ data: { can_manage_settings: false, default_environment_id: 7 } })
    await settle()
    expect(page.state().currentEnvId).toBeNull()
  })

  it('does not silently send when the project execution configuration failed to load', async () => {
    mocks.projectContext.mockRejectedValue(new Error('configuration unavailable'))
    const page = await mountPage()
    await page.click('[data-node="api_1"]')
    await page.click('[data-send]')
    expect(mocks.api.testApi).not.toHaveBeenCalled()
    expect(mocks.message.error).toHaveBeenCalledWith('项目执行配置加载失败，请刷新页面后重试')
  })
})
