// @vitest-environment jsdom
import { createApp, defineComponent, h, nextTick } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  api: Object.fromEntries([
    'getRequirements', 'getRequirement', 'getRequirementMetadata', 'getRequirementOverview', 'getRequirementNeighbors',
    'createRequirement', 'updateRequirement', 'deleteRequirement', 'getSprints', 'createSprint', 'updateSprint',
    'deleteSprint', 'getTags', 'createTag', 'updateTag', 'deleteTag',
    'getRequirementViews', 'createRequirementView', 'updateRequirementView', 'deleteRequirementView', 'getRequirementGroups', 'batchUpdateRequirements',
    'getRequirementComments', 'createRequirementComment', 'getRequirementActivities', 'getRequirementTracking', 'getRequirementTrackingCandidates',
    'addRequirementRelations', 'removeRequirementRelations', 'getLinkedApiCase', 'getRequirementExtensions', 'updateRequirementExtensions',
    'getRequirementProjection', 'updateRequirementPersonal', 'getRequirementSettings', 'updateRequirementSettings',
  ].map(name => [name, vi.fn()])),
  members: vi.fn(),
}))
vi.mock('../api/requirement', () => mocks.api)
vi.mock('../api/requirementProjection',()=>({getRequirementProjection:mocks.api.getRequirementProjection}))
vi.mock('../api/member', () => ({ getProjectMembers: mocks.members }))
vi.mock('element-plus', () => ({ ElMessage: { info: vi.fn(), success: vi.fn(), warning: vi.fn() }, ElMessageBox: { confirm: vi.fn(async () => true) } }))
vi.mock('../components/MainLayout.vue', async () => {
  const { h } = await import('vue')
  return { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } }
})
vi.mock('../components/ProjectSidebar.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/requirements/RequirementForm.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/requirements/RequirementActivity.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/requirements/RequirementTracking.vue', () => ({ default: { render: () => null } }))

import RequirementManagement from '../views/RequirementManagement.vue'
import RequirementDetail from '../views/RequirementDetail.vue'
import { ElMessage } from 'element-plus'
import { authState } from '../stores/auth'
import { saveRequirementListSession } from './requirementWorkbench'

const apps = []
const clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
const EmptyPage = defineComponent({ render: () => h('main', 'Other page') })
const Slot = defineComponent({ setup: (_, { slots }) => () => h('div', slots.default?.()) })
const Empty = defineComponent({ render: () => h('div') })
const Table = defineComponent({props:['data'],setup:props => () => h('div',{class:'el-scrollbar__wrap'},(props.data || []).map(row => h('button',{key:row.id,'data-requirement-id':row.id},row.title || String(row.id))))})

async function settle() { for (let count = 0; count < 10; count++) { await Promise.resolve(); await nextTick() } }
function clearCalls() { Object.values(mocks.api).forEach(mock => mock.mockClear()); mocks.members.mockClear() }
function requestCount() { return [...Object.values(mocks.api), mocks.members].reduce((count, mock) => count + mock.mock.calls.length, 0) }

async function mountRoute(path) {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:projectId/requirements', name: 'RequirementManagement', component: RequirementManagement },
    { path: '/projects/:projectId/requirements/:reqId', name: 'RequirementDetail', component: RequirementDetail },
    { path: '/other/:projectId', name: 'OtherManagement', component: RequirementManagement },
    { path: '/login', name: 'Login', component: EmptyPage },
    { path: '/projects/:projectId/apis', name: 'Apis', component: EmptyPage },
  ] })
  await router.push(path)
  const app = createApp({ render: () => h(RouterView) })
  app.config.warnHandler = () => {}
  app.component('ElConfigProvider', Slot)
  app.component('ElPopover', Slot)
  app.component('ElDialog', Empty)
  app.component('ElTable', Table)
  app.component('ElSkeleton', Empty)
  app.use(router)
  const container = document.createElement('div')
  document.body.append(container)
  app.mount(container)
  apps.push({ app, container })
  await settle()
  return { router, container, state: () => app._instance.subTree.component.subTree.component.setupState }
}

beforeEach(() => {
  Object.values(ElMessage).forEach(mock => mock.mockClear())
  authState.user = { id: 1, username: 'tester' }
  const entries = new Map()
  vi.stubGlobal('localStorage', { getItem: key => entries.get(key) ?? null, setItem: (key, value) => entries.set(key, value) })
  const sessionEntries = new Map()
  vi.stubGlobal('sessionStorage', { getItem:key => sessionEntries.get(key) ?? null, setItem:(key,value) => sessionEntries.set(key,value) })
  Object.values(mocks.api).forEach(mock => mock.mockReset().mockResolvedValue({ data: [] }))
  mocks.members.mockReset().mockResolvedValue({ data: [] })
  mocks.api.getRequirements.mockResolvedValue({ data: { items: [], total: 0, page: 1, per_page: 20 } })
  mocks.api.getRequirementMetadata.mockResolvedValue({ data: { statuses: [], priorities: [], permissions: { read: true, create: true, edit: true } } })
  mocks.api.getRequirementOverview.mockResolvedValue({ data: { total: 0, unfinished: 0, testing: 0, participating: 0 } })
  mocks.api.getRequirementNeighbors.mockResolvedValue({ data: { matches: true, previous_id: null, next_id: null } })
  mocks.api.getRequirementProjection.mockResolvedValue({data:{items:[],summary:{total:0,status_counts:{},date_range:{start:null,end:null}},snapshot:'empty',next_cursor:null,complete:true}})
  mocks.api.getRequirementGroups.mockResolvedValue({data:{groups:[],total:0}})
  mocks.api.getRequirement.mockImplementation(async (id, config) => ({ data: {
    id: Number(id), project_id: Number(config?.params?.project_id || 1), title: 'Requirement', version: '1',
    status: 'draft', priority: 'medium', assignee_ids: [], tags: [], description: '',
  } }))
})
afterEach(() => {
  apps.splice(0).forEach(({ app, container }) => { app.unmount(); container.remove() })
  if (clipboardDescriptor) Object.defineProperty(navigator, 'clipboard', clipboardDescriptor)
  else delete navigator.clipboard
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('requirement pages with real Vue Router navigation', () => {
  it('copies the drawer URL beside fullscreen and reopens the same requirement with list context', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const page = await mountRoute('/projects/1/requirements?projectName=testProject&page=3&statuses=testing&detail=7')
    const fullscreen = page.container.querySelector('[aria-label="在独立页打开"]')
    expect(fullscreen.nextElementSibling.getAttribute('aria-label')).toBe('复制需求链接')
    fullscreen.nextElementSibling.click()
    await settle()
    expect(writeText).toHaveBeenCalledTimes(1)
    const sharedUrl = new URL(writeText.mock.calls[0][0])
    expect(sharedUrl.origin).toBe(window.location.origin)
    expect(sharedUrl.pathname).toBe('/projects/1/requirements')
    expect(Object.fromEntries(sharedUrl.searchParams)).toEqual({projectName:'testProject',page:'3',statuses:'testing',detail:'7'})
    expect(ElMessage.success).toHaveBeenCalledWith('需求链接已复制')
    clearCalls()
    const reopened = await mountRoute(sharedUrl.pathname + sharedUrl.search)
    expect(reopened.state().detailId).toBe(7)
    expect(reopened.state().selectedDetail.id).toBe(7)
    expect(mocks.api.getRequirement).toHaveBeenCalledWith(7, expect.objectContaining({params:{project_id:1}}))
  })

  it.each(['unavailable', 'denied'])('shows an actionable message when clipboard access is %s', async state => {
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: state === 'unavailable' ? undefined : {writeText:vi.fn().mockRejectedValue(new Error('denied'))} })
    const page = await mountRoute('/projects/1/requirements?detail=7')
    const initial = page.router.currentRoute.value.fullPath
    await page.state().copyDetailLink()
    expect(ElMessage.warning).toHaveBeenCalledWith('复制失败，请复制浏览器地址栏中的链接分享需求。')
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(page.router.currentRoute.value.fullPath).toBe(initial)
    expect(page.state().copyingDetailLink).toBe(false)
  })

  it('ignores clipboard completion after closing the drawer', async () => {
    let finishCopy
    const writeText = vi.fn(() => new Promise(resolve => { finishCopy = resolve }))
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const page = await mountRoute('/projects/1/requirements?detail=7')
    const pending = page.state().copyDetailLink()
    await page.state().closeDetail()
    finishCopy()
    await pending
    expect(ElMessage.success).not.toHaveBeenCalled()
    expect(ElMessage.warning).not.toHaveBeenCalled()
  })

  it.each(['/projects/1/requirements?detail=7&statuses=testing', '/projects/1/requirements/7'])('does not request again while leaving %s for login', async initial => {
    const page = await mountRoute(initial)
    const oldState = page.state()
    clearCalls()
    await page.router.replace('/login')
    await settle()
    expect(requestCount()).toBe(0)
    await oldState.loadOptions()
    await oldState.refreshAll?.()
    await oldState.retryOptions?.()
    await oldState.loadRequirements?.()
    await settle()
    expect(requestCount()).toBe(0)
  })

  it.each(['/projects/1/requirements?detail=7', '/projects/1/requirements/7'])('does not refetch when identity expires on %s', async initial => {
    const page = await mountRoute(initial)
    clearCalls()
    authState.user = null
    await settle()
    expect(requestCount()).toBe(0)
    await page.router.replace('/login')
    await settle()
    expect(requestCount()).toBe(0)
  })

  it('loads alternate views from the full projection independently of the remembered table page',async()=>{
    const rows=Array.from({length:240},(_,index)=>({id:index+1,project_id:1,title:`Requirement ${index+1}`,status:'draft'}))
    mocks.api.getRequirementProjection.mockResolvedValue({data:{items:rows,summary:{total:240,status_counts:{draft:240},date_range:{start:null,end:null}},snapshot:'scope',next_cursor:null,complete:true}})
    const page=await mountRoute('/projects/1/requirements?layout=board&page=8&per_page=20')
    expect(mocks.api.getRequirements).not.toHaveBeenCalled()
    expect(page.state().projection.rows.value).toHaveLength(240)
    expect(mocks.api.getRequirementProjection.mock.calls[0][0]).not.toHaveProperty('page')
    expect(page.router.currentRoute.value.query.page).toBe('8')
  })

  it('restores the edited row focus after a full-scope refresh temporarily replaces its loaded batch',async()=>{
    const rows=Array.from({length:200},(_,index)=>({id:index+1,project_id:1,title:`Requirement ${index+1}`,status:'draft',version:'1'}))
    const data=(items,complete,cursor=null)=>({data:{items,summary:{total:200,status_counts:{draft:200},date_range:{start:null,end:null}},snapshot:'scope',next_cursor:cursor,complete}})
    mocks.api.getRequirementProjection.mockResolvedValueOnce(data(rows,true)).mockResolvedValueOnce(data(rows.slice(0,100),false,'100')).mockResolvedValueOnce(data(rows.slice(100),true))
    const page=await mountRoute('/projects/1/requirements?layout=tree')
    const focused=page.state().tableArea.querySelector('[data-requirement-id="150"]');focused.focus();await page.state().captureBeforeSave(rows[149])
    await page.state().onSaved(rows[149],true);await settle()
    expect(document.activeElement.dataset.requirementId).toBe('150')
    expect(page.state().projection.rows.value).toHaveLength(200)
  })

  it('loads only the destination page when switching between list and standalone detail', async () => {
    const page = await mountRoute('/projects/1/requirements?detail=7&statuses=testing')
    clearCalls()
    await page.router.push('/projects/1/requirements/7')
    await settle()
    expect(mocks.api.getRequirements).not.toHaveBeenCalled()
    expect(mocks.api.getRequirementOverview).not.toHaveBeenCalled()
    expect(mocks.api.getRequirementNeighbors).not.toHaveBeenCalled()
    expect(mocks.members.mock.calls).toEqual([[1]])
    expect(mocks.api.getRequirement).toHaveBeenCalledTimes(1)
    clearCalls()
    await page.router.push('/projects/1/requirements')
    await settle()
    expect(mocks.api.getRequirementMetadata).toHaveBeenCalledTimes(1)
    expect(mocks.members.mock.calls).toEqual([[1]])
    expect(mocks.api.getRequirements).toHaveBeenCalledTimes(1)
    expect(mocks.api.getRequirement).not.toHaveBeenCalled()
  })

  it.each([
    '/projects/NaN/requirements', '/projects/0/requirements', '/projects/1e2/requirements',
    '/projects/2147483648/requirements', '/projects/1/requirements/NaN', '/projects/1/requirements/0',
    '/other/1',
  ])('does not issue any request for invalid or foreign route %s', async path => {
    await mountRoute(path)
    expect(requestCount()).toBe(0)
  })

  it('invalidates a reused page when project parameters become invalid and resumes for a valid project', async () => {
    const page = await mountRoute('/projects/1/requirements')
    clearCalls()
    await page.router.push('/projects/NaN/requirements?statuses=done&detail=7')
    await settle()
    expect(requestCount()).toBe(0)
    await page.router.push('/projects/2/requirements')
    await settle()
    expect(mocks.api.getRequirements.mock.calls.map(([params]) => params.project_id)).toEqual([2])
    expect(mocks.members.mock.calls).toEqual([[2]])
    expect(mocks.api.getRequirementMetadata.mock.calls.map(([params]) => params.project_id)).toEqual([2])
  })

  it.each(['/projects/1/requirements', '/projects/1/requirements/7'])('keeps %s active if a later navigation guard cancels leaving', async initial => {
    const page = await mountRoute(initial)
    page.router.beforeEach(to => to.name === 'Login' ? false : true)
    await page.router.push('/login')
    expect(page.router.currentRoute.value.fullPath).toBe(initial)
    clearCalls()
    await page.state().loadOptions()
    await settle()
    expect(mocks.api.getRequirementMetadata.mock.calls.map(([params]) => params.project_id)).toEqual([1])
    expect(mocks.members.mock.calls).toEqual([[1]])
  })

  it.each(['search-first','detail-first'])('merges search and detail navigation before the previous router guard settles: %s', async order => {
    mocks.api.getRequirements.mockResolvedValue({data:{items:[{id:7,title:'Seven'}],total:1}})
    const page=await mountRoute('/projects/1/requirements')
    let release, entered=false
    const gate=new Promise(resolve=>{release=resolve})
    const unregister=page.router.beforeEach(async()=>{if(!entered){entered=true;await gate}return true})
    page.state().keywordInput='Seven'
    const first=order==='search-first'?page.state().applySearch():page.state().openDetail(7)
    await settle();expect(entered).toBe(true)
    const second=order==='search-first'?page.state().openDetail(7):page.state().applySearch()
    release();await Promise.all([first,second]);await settle();unregister()
    expect(page.router.currentRoute.value.query).toMatchObject({keyword:'Seven',detail:'7'})
    expect(page.state().detailId).toBe(7)
  })

  it('cancels a pending debounced query when navigating away', async () => {
    const page = await mountRoute('/projects/1/requirements')
    vi.useFakeTimers()
    page.state().keywordInput = 'pending search'
    page.state().scheduleSearch()
    clearCalls()
    await page.router.push('/login')
    await vi.advanceTimersByTimeAsync(400)
    await settle()
    expect(requestCount()).toBe(0)
    expect(page.router.currentRoute.value.name).toBe('Login')
  })

  it('ignores a delayed create result after identity loss without starting follow-up requests', async () => {
    const page = await mountRoute('/projects/1/requirements')
    let resolveCreate
    mocks.api.createRequirement.mockImplementation(() => new Promise(resolve => { resolveCreate = resolve }))
    const state = page.state()
    state.openCreate()
    state.createForm.title = 'Created just before expiry'
    state.createFormRef = { validate: async () => true, getCleanDescription: () => '' }
    const pending = state.submitCreate()
    await Promise.resolve()
    expect(mocks.api.createRequirement).toHaveBeenCalledTimes(1)
    authState.user = null
    await page.router.replace('/login')
    clearCalls()
    resolveCreate({ data: { id: 70, project_id: 1 } })
    await pending
    await settle()
    expect(requestCount()).toBe(0)
  })

  it.each(['table', 'tree'].flatMap(layout => [false, true].map(hasFocusId => ({ layout, hasFocusId }))))(
    'restores the saved $layout viewport without taking focus on initial entry (focusId: $hasFocusId)',
    async ({ layout, hasFocusId }) => {
      const path = `/projects/1/requirements?layout=${layout}`
      const rows = [{ id: 7, project_id: 1, title: 'Seven', status: 'draft' }]
      mocks.api.getRequirements.mockResolvedValue({ data: { items: rows, total: 1 } })
      mocks.api.getRequirementProjection.mockResolvedValue({ data: {
        items: rows, summary: { total: 1, status_counts: { draft: 1 }, date_range: { start: null, end: null } },
        snapshot: 'scope', next_cursor: null, complete: true,
      } })
      saveRequirementListSession(1, 1, path, { top: 240, left: 24, id: 7, offset: 0, ...(hasFocusId ? { focusId: 7 } : {}) })

      const originalRect = HTMLElement.prototype.getBoundingClientRect
      const geometry = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function () {
        if (this.dataset.requirementId === '7') {
          const scrollTop = this.closest('.el-scrollbar__wrap')?.scrollTop || 0
          return new DOMRect(0, 240 - scrollTop, 100, 36)
        }
        return originalRect.call(this)
      })
      const focusedInput = document.createElement('input')
      document.body.append(focusedInput)
      focusedInput.focus()
      try {
        // A fresh router with existing session storage also models a document reload.
        const page = await mountRoute(path)
        await vi.waitFor(() => expect(page.state().tableArea.querySelector('.el-scrollbar__wrap').scrollTop).toBe(240))
        expect(page.state().tableArea.querySelector('.el-scrollbar__wrap').scrollLeft).toBe(24)
        expect(document.activeElement).toBe(focusedInput)
      } finally {
        geometry.mockRestore()
        focusedInput.remove()
      }
    },
  )

  it.each(['return action', 'browser back'])('returns from standalone detail with filters, page, scroll and focus preserved via %s', async navigation => {
    mocks.api.getRequirements.mockResolvedValue({data:{items:[{id:7,title:'Seven'}],total:65}})
    const page = await mountRoute('/projects/1/requirements?page=3&statuses=testing&keyword=invoice')
    page.state().tableArea.querySelector('.el-scrollbar__wrap').scrollTop=240
    await page.state().openIndependent(7); await settle()
    expect(page.router.currentRoute.value.name).toBe('RequirementDetail')
    expect(page.router.currentRoute.value.query.returnTo).toContain('page=3')
    if (navigation === 'return action') await page.state().goBack()
    else page.router.back()
    await vi.waitFor(() => expect(page.router.currentRoute.value.name).toBe('RequirementManagement'))
    await settle()
    expect(page.router.currentRoute.value.query).toMatchObject({page:'3',statuses:'testing',keyword:'invoice'})
    await vi.waitFor(() => expect(page.state().tableArea.querySelector('.el-scrollbar__wrap').scrollTop).toBe(240))
    expect(document.activeElement.dataset.requirementId).toBe('7')
  })

  it('moves focus to a remaining row after an inline update removes the current row', async () => {
    const first={id:1,project_id:1,title:'One'}, second={id:2,project_id:1,title:'Two'}
    mocks.api.getRequirements.mockResolvedValue({data:{items:[first,second],total:2}})
    const page=await mountRoute('/projects/1/requirements')
    const trigger=page.state().tableArea.querySelector('[data-requirement-id="1"]'); trigger.focus()
    await page.state().captureBeforeSave(first)
    mocks.api.getRequirements.mockResolvedValue({data:{items:[second],total:1}})
    await page.state().onSaved(first,true); await settle()
    expect(document.activeElement.dataset.requirementId).toBe('2')
  })

  it('clears current-page selection when a query condition changes', async () => {
    const row={id:1,project_id:1,title:'One'}; mocks.api.getRequirements.mockResolvedValue({data:{items:[row],total:1}})
    const page=await mountRoute('/projects/1/requirements')
    page.state().onSelectionChange([row]); expect(page.state().selectedRows).toHaveLength(1)
    await page.router.push('/projects/1/requirements?statuses=testing'); await settle()
    expect(page.state().selectedRows).toEqual([])
  })
})
