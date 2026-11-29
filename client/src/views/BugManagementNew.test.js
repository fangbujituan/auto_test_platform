// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: Object.fromEntries(['getBugWorkbench', 'getBugMetadata', 'getBugViews', 'createBug', 'updateBugPersonal', 'getBugTree', 'getBugs'].map(name => [name, vi.fn()])),
  confirm: vi.fn(), beforeClose: vi.fn(), validate: vi.fn(), detailDirty: false, detailBusy: false,
}))
vi.mock('../api/bug', () => mocks.api)
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn(), warning: vi.fn(), info: vi.fn() } }))
vi.mock('../utils/requirementConfirmation', () => ({ REQUIREMENT_Z_INDEX: 10000, useRequirementConfirm: () => mocks.confirm }))
vi.mock('../components/MainLayout.vue', async () => { const { h } = await import('vue'); return { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } } })
vi.mock('../components/ProjectSidebar.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/bugs/BugViews.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/bugs/BugAdvancedFilter.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/bugs/BugAlternateViews.vue', async () => { const { h } = await import('vue'); return { default: { props: ['mode', 'rows', 'total'], setup: props => () => h('div', { 'data-layout': props.mode }, `${props.rows.length}/${props.total}`) } } })
vi.mock('../components/bugs/BugForm.vue', async () => {
  const { h } = await import('vue')
  return { default: { props: ['modelValue'], setup(props, { expose }) {
    expose({ validate: mocks.validate, getCleanDescription: () => props.modelValue.description })
    return () => h('div', { 'data-bug-form': true }, props.modelValue.title)
  } } }
})
vi.mock('../components/bugs/BugDetailContent.vue', async () => {
  const { h, watch } = await import('vue')
  return { default: { props: ['projectId', 'bugId'], emits: ['loaded', 'saved', 'deleted'], setup(props, { emit, expose }) {
    expose({ beforeClose: mocks.beforeClose, get isDirty() { return mocks.detailDirty }, get saving() { return mocks.detailBusy } })
    watch(() => [props.projectId, props.bugId], () => emit('loaded', { id: props.bugId, project_id: props.projectId, title: `Bug ${props.bugId}`, bug_number: `BUG${props.bugId}`, status: 'open', priority: 'medium' }), { immediate: true })
    return () => h('div', { 'data-detail-id': props.bugId, class: 'bug-detail-content' }, `Bug ${props.bugId}`)
  } } }
})

import BugManagementNew from './BugManagementNew.vue'
import { authState } from '../stores/auth'
import { getBugDrafts } from '../utils/bugWorkbench'
import { ElMessage } from 'element-plus'

const apps = []
const Empty = defineComponent({ render: () => h('div') })
const Slot = defineComponent({ setup: (_, { slots }) => () => h('div', slots.default?.()) })
const Button = defineComponent({ props: ['disabled', 'loading', 'icon', 'type', 'link', 'text', 'plain'], setup: (props, { slots, attrs }) => () => h('button', { ...attrs, disabled: props.disabled }, slots.default?.()) })
const Dialog = defineComponent({ props: ['modelValue'], setup: (props, { slots }) => () => props.modelValue ? h('section', [slots.default?.(), slots.footer?.()]) : null })
const Table = defineComponent({ props: ['data'], setup: (props, { expose }) => { expose({ clearSelection() {} }); return () => h('div', props.data.map(row => h('span', { 'data-row': row.id }, row.title))) } })
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no }); return { promise, resolve, reject } }
async function settle() { for (let i = 0; i < 12; i++) { await Promise.resolve(); await nextTick() } }
const list = (project = 1, title = 'Current') => ({ data: { items: [{ id: 1, project_id: project, title, status: 'open', priority: 'medium' }, { id: 2, project_id: project, title: 'Second', status: 'resolved', priority: 'high' }], total: 2, page: 1, per_page: 20, stats: { total: 2, completed: 1, participants: 2, mine: 1, groups: [] } } })
async function mountRoute(path = '/projects/1/bugs-new') {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:projectId/bugs-new', name: 'BugManagementNew', component: BugManagementNew },
    { path: '/projects/:projectId/bugs', name: 'BugManagement', component: BugManagementNew },
    { path: '/projects/:projectId/requirements/:reqId', name: 'RequirementDetail', component: Empty },
    { path: '/other/:projectId', name: 'Other', component: BugManagementNew },
    { path: '/login', name: 'Login', component: Empty },
  ] })
  await router.push(path)
  const app = createApp({ render: () => h(RouterView) }); app.config.warnHandler = () => {}
  for (const component of ['ElConfigProvider', 'ElPopover', 'ElRadioGroup', 'ElCheckbox', 'ElTag', 'ElAlert', 'ElEmpty', 'ElIcon']) app.component(component, Slot)
  for (const component of ['ElInput', 'ElSelect', 'ElOption', 'ElRadioButton', 'ElPagination', 'ElTableColumn', 'ElSkeleton']) app.component(component, Empty)
  app.component('ElButton', Button); app.component('ElDialog', Dialog); app.component('ElTable', Table)
  app.directive('loading', {})
  app.use(router)
  const container = document.createElement('div'); document.body.append(container); app.mount(container); apps.push({ app, container })
  await settle()
  return { router, container, state: () => app._instance.subTree.component.subTree.component.setupState }
}

beforeEach(() => {
  authState.user = { id: 1, username: 'tester' }
  Object.values(mocks.api).forEach(fn => fn.mockReset().mockResolvedValue({ data: [] }))
  Object.values(ElMessage).forEach(fn => fn.mockReset())
  mocks.confirm.mockReset().mockResolvedValue(true); mocks.beforeClose.mockReset().mockResolvedValue(true); mocks.validate.mockReset().mockResolvedValue(true)
  mocks.detailDirty = false; mocks.detailBusy = false
  mocks.api.getBugWorkbench.mockImplementation(async project => list(project))
  mocks.api.getBugMetadata.mockResolvedValue({ data: { statuses: [{ value: 'open', label: '待处理' }, { value: 'resolved', label: '已解决' }], priorities: [{ value: 'medium', label: 'P2' }], members: [], permissions: { create: true, edit: true, delete: true, manage_views: true } } })
  mocks.api.createBug.mockResolvedValue({ data: { id: 9, project_id: 1 } })
  const storage = new Map()
  vi.stubGlobal('localStorage', { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) })
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: vi.fn().mockResolvedValue(undefined) } })
})
afterEach(() => { apps.splice(0).forEach(({ app, container }) => { app.unmount(); container.remove() }); vi.useRealTimers(); vi.unstubAllGlobals() })

describe('Bug workbench route integration', () => {
  it.each(['/projects/1/bugs', '/projects/1/bugs-new'])('opens %s as an independent workbench with relation/detail deep links', async path => {
    const page = await mountRoute(`${path}?requirement_id=7&bug_id=2&priority=high`)
    expect(mocks.api.getBugWorkbench).toHaveBeenCalledWith(1, expect.objectContaining({ requirement_id: 7, priority: 'high' }), expect.objectContaining({ signal: expect.any(AbortSignal) }))
    expect(page.state().selectedDetail.id).toBe(2)
    expect(page.container.querySelector('[data-detail-id="2"]')).not.toBeNull()
    expect(mocks.api.updateBugPersonal).toHaveBeenCalledWith(1, 2, { viewed: true }, { silentError: true })
    expect(mocks.api.getBugTree).not.toHaveBeenCalled(); expect(mocks.api.getBugs).not.toHaveBeenCalled()
    expect(page.container.textContent).not.toContain('新建目录')
    expect(page.container.querySelector('[aria-label="缺陷分组"]').getAttribute('placeholder')).toBe('不分组')
    await page.state().closeDetail(); await settle()
    expect(page.router.currentRoute.value.query).toEqual({ requirement_id: '7', priority: 'high' })
    expect(page.state().rows).toHaveLength(2)
  })

  it('shares the drawer URL with list context and preserves it across previous/next navigation', async () => {
    const page = await mountRoute('/projects/1/bugs-new?scope=created&requirement_id=7&bug_id=1')
    await page.state().copyDetailLink()
    const url = new URL(navigator.clipboard.writeText.mock.calls[0][0])
    expect(url.pathname).toBe('/projects/1/bugs-new')
    expect(Object.fromEntries(url.searchParams)).toEqual({ scope: 'created', requirement_id: '7', bug_id: '1' })
    expect(page.state().nextId).toBe(2); expect(page.state().previousId).toBeNull()
    await page.state().openDetail(page.state().nextId); await settle()
    expect(page.state().detailId).toBe(2); expect(page.state().previousId).toBe(1)
    expect(page.router.currentRoute.value.query.scope).toBe('created')
  })

  it('loads a shared saved view before querying its filters and preserves subsequent URL edits', async () => {
    mocks.api.getBugViews.mockResolvedValue({ data: [{ id: 8, config: { status: 'resolved', layout: 'board', scope: 'all' } }] })
    const page = await mountRoute('/projects/1/bugs-new?view_id=8&bug_id=2')
    await vi.waitFor(() => expect(page.state().state.status).toBe('resolved')); expect(page.state().state.layout).toBe('board')
    expect(mocks.api.getBugWorkbench.mock.calls.every(([, params]) => params.status === 'resolved')).toBe(true)
    await page.state().changeQuery({ priority: 'high', page: 1 }); await settle()
    expect(page.router.currentRoute.value.query.view_dirty).toBe('1')
    expect(page.state().state.priority).toBe('high')
    expect(mocks.api.getBugViews).toHaveBeenCalledTimes(1)
  })

  it('does not substitute a default list when a shared view is unavailable', async () => {
    mocks.api.getBugViews.mockResolvedValue({ data: [] })
    const page = await mountRoute('/projects/1/bugs-new?view_id=9')
    expect(page.state().viewError).toContain('视图不存在')
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    await page.state().clearView(); await settle()
    expect(page.state().rows).toHaveLength(2)
  })

  it('does not let a delayed saved view overwrite newer query edits', async () => {
    const view = deferred()
    mocks.api.getBugViews.mockReturnValue(view.promise)
    const page = await mountRoute('/projects/1/bugs-new?view_id=8')
    await page.state().changeQuery({ priority: 'high' }); await settle()
    view.resolve({ data: [{ id: 8, config: { status: 'resolved', priority: 'low' } }] }); await settle()
    expect(page.state().state.priority).toBe('high')
    expect(page.state().state.status).toBe('')
    expect(page.state().rows).toHaveLength(2)
  })

  it('records revisiting an earlier defect while avoiding repeated loaded-event writes', async () => {
    const page = await mountRoute('/projects/1/bugs-new?bug_id=1')
    page.state().onDetailLoaded(page.state().selectedDetail)
    expect(mocks.api.updateBugPersonal).toHaveBeenCalledTimes(1)
    await page.state().openDetail(2); await settle()
    await page.state().openDetail(1); await settle()
    expect(mocks.api.updateBugPersonal.mock.calls.map(call => call[1])).toEqual([1, 2, 1])
  })

  it('aborts old-project requests and ignores their late results', async () => {
    const old = deferred()
    mocks.api.getBugWorkbench.mockImplementation(project => project === 1 ? old.promise : Promise.resolve(list(project, 'New project')))
    const page = await mountRoute('/projects/1/bugs-new')
    const signal = mocks.api.getBugWorkbench.mock.calls[0][2].signal
    await page.router.push('/projects/2/bugs-new'); await settle()
    expect(signal.aborted).toBe(true)
    old.resolve(list(1, 'Old project')); await settle()
    expect(page.state().rows[0].title).toBe('New project')
    expect(page.state().rows[0].project_id).toBe(2)
  })

  it('clears identity-scoped data without refetching after logout or unsupported routes', async () => {
    const page = await mountRoute('/projects/1/bugs-new?bug_id=1')
    Object.values(mocks.api).forEach(fn => fn.mockClear())
    authState.user = null; await settle()
    expect(page.state().rows).toEqual([]); expect(page.state().selectedDetail).toBeNull()
    await page.state().refreshAll(); await settle()
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    await page.router.push('/other/2'); await settle()
    expect(mocks.api.getBugMetadata).not.toHaveBeenCalled()
  })

  it('does not reuse results from the previous account', async () => {
    const old = deferred()
    mocks.api.getBugWorkbench.mockReturnValueOnce(old.promise).mockResolvedValue(list(1, 'New account'))
    const page = await mountRoute()
    authState.user = { id: 2 }; await settle()
    old.resolve(list(1, 'Old account')); await settle()
    expect(page.state().rows[0].title).toBe('New account')
  })

  it.each(['/other/1', '/projects/0/bugs-new', '/projects/wrong/bugs-new'])('does not request data for invalid route %s', async path => {
    await mountRoute(path)
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    expect(mocks.api.getBugMetadata).not.toHaveBeenCalled()
  })

  it('rejects malformed advanced query links without silently querying all defects', async () => {
    const page = await mountRoute('/projects/1/bugs-new?advanced_filter=invalid')
    expect(page.state().state.filter_error).toContain('高级筛选无效')
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    await page.state().clearFilters(); await settle()
    expect(page.state().rows).toHaveLength(2)
  })

  it.each(['bug_id=invalid', 'bug_id=1&bug_id=2'])('warns for %s and clears only the invalid defect parameter', async invalid => {
    const page = await mountRoute(`/projects/1/bugs-new?${invalid}&view_id=8&view_dirty=1&requirement_id=7&priority=high`)
    expect(page.state().invalidLinkFields).toEqual(['bug_id'])
    expect(page.container.querySelector('[role="alert"]').getAttribute('title')).toContain('缺陷编号无效')
    expect(page.state().detailId).toBeNull()
    expect(mocks.api.updateBugPersonal).not.toHaveBeenCalled()
    await page.state().clearInvalidLinkParameters(); await settle()
    expect(page.router.currentRoute.value.query).toEqual({ view_id: '8', view_dirty: '1', requirement_id: '7', priority: 'high' })
    expect(page.state().invalidLinkFields).toEqual([])
    expect(page.state().activeViewId).toBe(8)
  })

  it.each(['view_id=invalid', 'view_id=8&view_id=9'])('does not load a broad default list for %s and preserves valid detail/filter context', async invalid => {
    const page = await mountRoute(`/projects/1/bugs-new?${invalid}&bug_id=2&requirement_id=7&priority=high`)
    expect(page.state().invalidLinkFields).toEqual(['view_id'])
    expect(page.container.querySelector('[role="alert"]').getAttribute('title')).toContain('视图编号无效')
    expect(mocks.api.getBugViews).not.toHaveBeenCalled()
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    expect(page.state().detailId).toBe(2)
    await page.state().clearInvalidLinkParameters(); await settle()
    expect(page.router.currentRoute.value.query).toEqual({ bug_id: '2', requirement_id: '7', priority: 'high' })
    expect(page.state().selectedDetail.id).toBe(2)
    expect(mocks.api.getBugWorkbench).toHaveBeenCalledWith(1, expect.objectContaining({ requirement_id: 7, priority: 'high' }), expect.any(Object))
  })

  it('blocks drawer navigation and browser unload while unsaved detail edits exist', async () => {
    const page = await mountRoute('/projects/1/bugs-new?bug_id=1')
    mocks.beforeClose.mockResolvedValue(false); mocks.detailDirty = true
    await page.state().openDetail(2); await settle()
    expect(page.state().detailId).toBe(1)
    const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    mocks.beforeClose.mockResolvedValue(true)
    await page.state().openDetail(2); await settle()
    expect(page.state().detailId).toBe(2)
  })

  it('closes a deleted detail even while the child is completing its delete request', async () => {
    const page = await mountRoute('/projects/1/bugs-new?bug_id=1')
    mocks.beforeClose.mockResolvedValue(false); mocks.detailBusy = true
    await page.state().onDetailDeleted(1); await settle()
    expect(page.state().detailId).toBeNull()
    expect(mocks.beforeClose).not.toHaveBeenCalled()
  })

  it('retries an unchanged failed create with the same request key and preserves form state', async () => {
    const page = await mountRoute(); page.state().openCreate(); await settle()
    page.state().createForm = { ...page.state().createForm, title: 'New defect', description: '<p>Steps</p>' }
    mocks.api.createBug.mockRejectedValueOnce(new Error('Network interrupted'))
    expect(await page.state().submitCreate()).toBe(false)
    expect(page.state().createVisible).toBe(true); expect(page.state().createForm.title).toBe('New defect')
    expect(await page.state().submitCreate()).toBe(true)
    const [first, second] = mocks.api.createBug.mock.calls
    expect(first[1].client_request_id).toBe(second[1].client_request_id)
    expect(second[1]).not.toHaveProperty('folder_id')
    expect(page.state().createVisible).toBe(false)
  })

  it('keeps saved drafts scoped by account/project and cancellation creates no bug', async () => {
    const page = await mountRoute(); page.state().openCreate(); await settle()
    page.state().createForm = { ...page.state().createForm, title: 'Draft only' }
    expect(page.state().saveDraft()).toBe(true)
    expect(getBugDrafts(1, 1)[0].form.title).toBe('Draft only')
    expect(getBugDrafts(2, 1)).toEqual([]); expect(getBugDrafts(1, 2)).toEqual([])
    await page.state().closeCreate(); expect(page.state().createVisible).toBe(false)
    page.state().openDrafts(); page.state().restoreDraft(page.state().drafts[0]); await settle()
    expect(page.state().createForm.title).toBe('Draft only')
    expect(mocks.api.createBug).not.toHaveBeenCalled()
  })

  it('uses a new create key when a failed saved draft is restored and changed', async () => {
    const page = await mountRoute(); page.state().openCreate(); await settle()
    page.state().createForm = { ...page.state().createForm, title: 'First payload', description: '<p>Steps</p>' }
    mocks.api.createBug.mockRejectedValueOnce(new Error('Network interrupted'))
    await page.state().submitCreate()
    const firstKey = mocks.api.createBug.mock.calls[0][1].client_request_id
    page.state().saveDraft(); await page.state().closeCreate()
    page.state().openDrafts(); page.state().restoreDraft(page.state().drafts[0]); await settle()
    page.state().createForm = { ...page.state().createForm, title: 'Changed payload' }
    await page.state().submitCreate()
    expect(mocks.api.createBug.mock.calls[1][1].client_request_id).not.toBe(firstKey)
    expect(getBugDrafts(1, 1)).toEqual([])
  })

  it('resets continuous creation and gives the next record its own request key', async () => {
    const page = await mountRoute('/projects/1/bugs-new?requirement_id=7')
    page.state().openCreate(); await settle()
    page.state().continuousCreate = true
    page.state().createForm = { ...page.state().createForm, title: 'First', description: '<p>First steps</p>' }
    await page.state().submitCreate(); await settle()
    expect(page.state().createVisible).toBe(true)
    expect(page.state().createForm.title).toBe('')
    expect(page.state().createForm.related_requirement_ids).toEqual([7])
    page.state().createForm = { ...page.state().createForm, title: 'Second', description: '<p>Second steps</p>' }
    await page.state().submitCreate()
    expect(mocks.api.createBug.mock.calls[0][1].client_request_id).not.toBe(mocks.api.createBug.mock.calls[1][1].client_request_id)
  })

  it('does not lose an unsaved create when leaving is cancelled', async () => {
    const page = await mountRoute(); page.state().openCreate(); await settle()
    page.state().createForm = { ...page.state().createForm, title: 'Keep me' }
    mocks.confirm.mockRejectedValue('cancel')
    await page.router.push('/projects/2/bugs-new'); await settle()
    expect(page.router.currentRoute.value.params.projectId).toBe('1')
    expect(page.state().createForm.title).toBe('Keep me')
  })

  it('uses server pagination for filters and does not refetch for presentation-only changes', async () => {
    const page = await mountRoute()
    mocks.api.getBugWorkbench.mockClear()
    await page.state().changeQuery({ layout: 'metrics', density: 'compact' }); await settle()
    expect(mocks.api.getBugWorkbench).not.toHaveBeenCalled()
    await page.state().changeQuery({ status: 'resolved', per_page: 50, page: 1 }); await settle()
    expect(mocks.api.getBugWorkbench).toHaveBeenLastCalledWith(1, expect.objectContaining({ status: 'resolved', per_page: 50 }), expect.any(Object))
  })
})
