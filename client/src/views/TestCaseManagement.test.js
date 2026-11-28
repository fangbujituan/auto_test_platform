// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  cases: Object.fromEntries(['getTestCases', 'getTestCase', 'createTestCase', 'updateTestCase', 'deleteTestCase'].map(key => [key, vi.fn()])),
  folders: Object.fromEntries(['getFolders', 'createFolder', 'updateFolder', 'deleteFolder', 'initProjectFolders', 'getTestCaseFolderTree'].map(key => [key, vi.fn()])),
  confirmLeave: vi.fn(), deleteConfirm: vi.fn(), setCurrentKey: vi.fn(),
}))
vi.mock('../api/testCase', () => mocks.cases)
vi.mock('../api/folder', () => mocks.folders)
vi.mock('element-plus', () => ({
  ElMessage: { info: vi.fn(), success: vi.fn(), warning: vi.fn(), error: vi.fn() },
  ElMessageBox: { confirm: mocks.deleteConfirm },
}))
vi.mock('../components/MainLayout.vue', async () => {
  const { h } = await import('vue')
  return { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } }
})
vi.mock('../components/ProjectSidebar.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/requirements/LinkedRequirements.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/requirements/ManagedCaseExecution.vue', async () => {
  const { h } = await import('vue')
  return { default: {
    props: ['projectId', 'caseId'],
    setup(props, { expose }) {
      expose({ confirmLeave: mocks.confirmLeave })
      return () => h('section', { 'data-execution-case': props.caseId })
    },
  } }
})

import TestCaseManagement from './TestCaseManagement.vue'

const apps = []
const Empty = defineComponent({ render: () => null })
const Slot = defineComponent({ setup: (_, { slots }) => () => h('div', slots.default?.()) })
const Button = defineComponent({ setup: (_, { slots }) => () => h('button', slots.default?.()) })
const node = id => ({ type: 'case', raw_id: id, id, name: `Case ${id}` })
const folder = { type: 'folder', raw_id: 4, id: 4, name: 'Folder', children: [node(1), node(2), node(3)] }
const Tree = defineComponent({
  props: ['data'], emits: ['node-click'],
  setup(props, { emit, expose }) {
    expose({ setCurrentKey: mocks.setCurrentKey })
    const renderNode = data => h('div', [
      h('button', { 'data-node': `${data.type}_${data.raw_id}`, onClick: () => emit('node-click', data) }, data.name),
      ...(data.children || []).map(renderNode),
    ])
    return () => h('div', props.data.map(renderNode))
  },
})

async function settle() { for (let count = 0; count < 10; count++) { await Promise.resolve(); await nextTick() } }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
async function mountPage() {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:projectId/cases', name: 'TestCaseManagement', component: TestCaseManagement },
    { path: '/other', name: 'Other', component: Empty },
  ] })
  await router.push('/projects/1/cases?case_id=1')
  const app = createApp({ render: () => h(RouterView) })
  app.config.warnHandler = () => {}
  app.directive('loading', () => {})
  for (const name of ['ElScrollbar', 'ElTag', 'ElDescriptions', 'ElDescriptionsItem', 'ElText', 'ElIcon', 'ElDropdown', 'ElAlert']) app.component(name, Slot)
  app.component('ElDialog', Empty)
  app.component('ElTree', Tree)
  app.component('ElButton', Button)
  app.use(router)
  const container = document.createElement('div'); document.body.append(container); app.mount(container)
  apps.push({ app, container })
  await settle()
  mocks.confirmLeave.mockClear(); mocks.cases.getTestCase.mockClear(); mocks.folders.getTestCaseFolderTree.mockClear(); mocks.setCurrentKey.mockClear()
  const state = () => app._instance.subTree.component.subTree.component.setupState
  return { router, container, state, async click(key) { container.querySelector(`[data-node="${key}"]`).click(); await settle() } }
}

beforeEach(() => {
  Object.values(mocks.cases).forEach(mock => mock.mockReset().mockResolvedValue({}))
  Object.values(mocks.folders).forEach(mock => mock.mockReset().mockResolvedValue({ data: [] }))
  mocks.cases.getTestCase.mockImplementation(async id => ({ id: Number(id), title: `Case ${id}`, project_id: 1, case_no: `TC-${id}`, api_ids: [] }))
  mocks.folders.getTestCaseFolderTree.mockImplementation(async () => ({ data: structuredClone([folder]) }))
  mocks.confirmLeave.mockReset().mockResolvedValue(true)
  mocks.deleteConfirm.mockReset().mockResolvedValue(true)
  mocks.setCurrentKey.mockReset()
})
afterEach(() => { apps.splice(0).forEach(({ app, container }) => { app.unmount(); container.remove() }) })

describe('managed case page protects unfinished manual execution records', () => {
  it('keeps the same detail and tree highlight when another case or folder is cancelled', async () => {
    const page = await mountPage()
    mocks.confirmLeave.mockResolvedValue(false)
    await page.click('case_2')
    expect(page.state().currentCase.id).toBe(1)
    expect(page.container.querySelector('[data-execution-case]').dataset.executionCase).toBe('1')
    expect(mocks.cases.getTestCase).not.toHaveBeenCalled()
    expect(mocks.setCurrentKey).toHaveBeenLastCalledWith('case_1', true)
    await page.click('folder_4')
    expect(page.state().currentCase.id).toBe(1)
    expect(page.state().currentFolder).toBeNull()
  })

  it('preserves drafts on repeated selection of the currently open case', async () => {
    const page = await mountPage()
    await page.click('case_1')
    expect(mocks.confirmLeave).not.toHaveBeenCalled()
    expect(mocks.cases.getTestCase).not.toHaveBeenCalled()
    expect(page.state().currentCase.id).toBe(1)
  })

  it('waits for permission to leave before fetching and switching to another case', async () => {
    const page = await mountPage(), confirmation = deferred()
    mocks.confirmLeave.mockReturnValue(confirmation.promise)
    await page.click('case_2')
    expect(mocks.cases.getTestCase).not.toHaveBeenCalled()
    expect(page.state().currentCase.id).toBe(1)
    confirmation.resolve(true); await settle()
    expect(mocks.cases.getTestCase).toHaveBeenCalledExactlyOnceWith(2)
    expect(page.container.querySelector('[data-execution-case]').dataset.executionCase).toBe('2')
  })

  it('cancels refresh without clearing the selected detail or fetching a replacement tree', async () => {
    const page = await mountPage()
    mocks.confirmLeave.mockResolvedValue(false)
    await page.state().loadTree(); await settle()
    expect(page.state().currentCase.id).toBe(1)
    expect(page.state().loading).toBe(false)
    expect(mocks.folders.getTestCaseFolderTree).not.toHaveBeenCalled()
    expect(mocks.cases.getTestCase).not.toHaveBeenCalled()
  })

  it('blocks delete while the record refuses leaving, and deletes after an allowed leave', async () => {
    const page = await mountPage()
    mocks.confirmLeave.mockResolvedValue(false)
    await page.state().deleteCaseConfirm(page.state().currentCase); await settle()
    expect(mocks.deleteConfirm).not.toHaveBeenCalled()
    expect(mocks.cases.deleteTestCase).not.toHaveBeenCalled()
    expect(page.state().currentCase.id).toBe(1)
    mocks.confirmLeave.mockResolvedValue(true)
    await page.state().deleteCaseConfirm(page.state().currentCase); await settle()
    expect(mocks.deleteConfirm).toHaveBeenCalledTimes(1)
    expect(mocks.cases.deleteTestCase).toHaveBeenCalledExactlyOnceWith(1)
  })

  it('shares a pending confirmation across rapid selections and applies only the final target', async () => {
    const page = await mountPage(), confirmation = deferred()
    mocks.confirmLeave.mockReturnValue(confirmation.promise)
    await page.click('case_2'); await page.click('case_3')
    expect(mocks.confirmLeave).toHaveBeenCalledTimes(1)
    confirmation.resolve(true); await settle()
    expect(mocks.cases.getTestCase).toHaveBeenCalledExactlyOnceWith(3)
    expect(page.state().currentCase.id).toBe(3)
  })

  it('ignores a late detail response from an earlier selection', async () => {
    const page = await mountPage(), oldResponse = deferred()
    mocks.cases.getTestCase.mockImplementation(id => id === 2 ? oldResponse.promise : Promise.resolve({ id, title: `Case ${id}`, api_ids: [] }))
    await page.click('case_2'); await page.click('case_3')
    expect(page.state().currentCase.id).toBe(3)
    oldResponse.resolve({ id: 2, title: 'Old response', api_ids: [] }); await settle()
    expect(page.state().currentCase.id).toBe(3)
  })
})
