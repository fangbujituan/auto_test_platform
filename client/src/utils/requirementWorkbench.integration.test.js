import { readFileSync } from 'node:fs'
import { computed, effectScope, nextTick, reactive, ref, watch } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as stateTools from './requirementWorkbench'
import { createRequirementProjectionLoader } from './requirementProjection'

// Exercise the actual setup logic with reactive route state and deferred API responses.
// Browser rendering is covered separately; this harness needs no DOM or editor runtime.
function setupLogic(file, bindings, exposed) {
  const source = readFileSync(new URL(file, import.meta.url), 'utf8')
    .split('<script setup>')[1].split('</script>')[0].replace(/^import[^\n]*\n/gm, '')
  return new Function(...Object.keys(bindings), `${source}\nreturn {${exposed.join(',')}}`)(...Object.values(bindings))
}

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

async function flush() { for (let turn = 0; turn < 8; turn++) { await Promise.resolve(); await nextTick() } }
const scopes = []

function workbench(query = {}) {
  const route = reactive({ name: 'RequirementManagement', params: { projectId: '1' }, query, path: '/projects/1/requirements' })
  const authState = reactive({ user: { id: 1, is_platform_admin: false } })
  const api = {
    getRequirements: vi.fn(async () => ({ data: { items: [], total: 0 } })),
    getRequirement: vi.fn(async id => ({ data: { id, project_id: 1 } })),
    getRequirementMetadata: vi.fn(async () => ({ data: { statuses: [], priorities: [], permissions: { create: true, edit: true } } })),
    getRequirementOverview: vi.fn(async () => ({ data: { total: 0 } })),
    getRequirementNeighbors: vi.fn(async () => ({ data: { matches: true, previous_id: null, next_id: null } })),
    createRequirement: vi.fn(async () => ({ data: { id: 99, project_id: 1 } })),
    getSprints: vi.fn(async () => ({ data: [] })), getTags: vi.fn(async () => ({ data: [] })),
    getProjectMembers: vi.fn(async () => ({ data: [] })), deleteRequirement: vi.fn(async () => ({})), updateRequirementPersonal:vi.fn(async () => ({data:{followed:true,favorited:false}})), updateTag:vi.fn(async () => ({data:{}})),
  }
  const router = { push: vi.fn(async () => {}), replace: vi.fn(async () => {}) }
  const scope = effectScope()
  scopes.push(scope)
  const result = scope.run(() => setupLogic('../views/RequirementManagement.vue', {
    ...stateTools, ...api, createRequirementProjectionLoader, getRequirementProjection:vi.fn(), computed, nextTick, ref, watch, authState,
    useRoute: () => route, useRouter: () => router,
    defineOptions: vi.fn(),
    onBeforeRouteLeave: vi.fn(), onBeforeRouteUpdate: vi.fn(), onMounted: vi.fn(), onBeforeUnmount: vi.fn(),
    ElMessage: { info: vi.fn(), success: vi.fn(), warning: vi.fn() },
    useRequirementConfirm: () => vi.fn(async () => true),
  }, [
    'loadOptions', 'loadRequirements', 'loadOverview', 'refreshAll', 'apiParams', 'onDetailLoaded', 'navigateNeighbor',
    'captureBeforeSave', 'openCreate', 'submitCreate', 'guardLeave', 'onSaved',
    'requirements', 'metadata', 'overview', 'preferences', 'detailRef', 'createFormRef', 'createForm', 'createVisible', 'creating', 'continuousCreate', 'createError', 'saveDraft', 'restoreDraft', 'openDrafts', 'drafts', 'draftError', 'togglePersonal', 'personalSaving', 'saveTag', 'editingTag', 'tagError', 'onConfigurationSaved', 'notice',
  ]))
  return { ...result, route, authState, api, router }
}

beforeEach(() => {
  const entries = new Map()
  vi.stubGlobal('localStorage', { getItem: key => entries.get(key) ?? null, setItem: (key, value) => entries.set(key, value) })
})
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals() })

describe('requirement workbench asynchronous integration', () => {
  it('clears old project data and permissions immediately and ignores its delayed responses', async () => {
    const page = workbench(), oldList = deferred(), oldMeta = deferred(), oldOverview = deferred()
    page.api.getRequirements.mockImplementation(({ project_id }) => project_id === 1 ? oldList.promise : Promise.resolve({ data: { items: [{ id: 20 }], total: 1 } }))
    page.api.getRequirementMetadata.mockImplementation(({ project_id }) => project_id === 1 ? oldMeta.promise : Promise.resolve({ data: { permissions: { create: false }, statuses: [], priorities: [] } }))
    page.api.getRequirementOverview.mockImplementation(({ project_id }) => project_id === 1 ? oldOverview.promise : Promise.resolve({ data: { total: 2 } }))
    page.requirements.value = [{ id: 10 }]
    page.metadata.value.permissions = { create: true }
    stateTools.saveRequirementPreferences(1, 2, { columns: ['tags'], density: 'compact' })
    const pending = [page.loadRequirements(), page.loadOptions(), page.loadOverview()]
    page.route.params.projectId = '2'
    expect(page.requirements.value).toEqual([])
    expect(page.metadata.value.permissions).toEqual({})
    expect(page.preferences.value).toEqual({ columns: ['tags'], density: 'compact' })
    await flush()
    expect(page.requirements.value).toEqual([{ id: 20 }])
    oldList.resolve({ data: { items: [{ id: 10 }], total: 1 } })
    oldMeta.resolve({ data: { permissions: { create: true } } })
    oldOverview.resolve({ data: { total: 100 } })
    await Promise.all(pending)
    expect(page.requirements.value).toEqual([{ id: 20 }])
    expect(page.metadata.value.permissions.create).toBe(false)
    expect(page.overview.value.total).toBe(2)
  })

  it('keeps recent traversal stable while recording visits and refreshes history explicitly', () => {
    for (const id of [3, 2, 1]) stateTools.recordRecentRequirement(1, 1, id)
    const page = workbench({ scope: 'recent', detail: '2' })
    page.onDetailLoaded({ id: 2, project_id: 1 })
    page.onDetailLoaded({ id: 3, project_id: 1 })
    expect(stateTools.getRecentRequirements(1, 1)).toEqual([3, 2, 1])
    expect(page.apiParams().recent_ids).toBe('1,2,3')
    page.refreshAll()
    expect(page.apiParams().recent_ids).toBe('3,2,1')
  })

  it('locks creation during validation and submits sanitized description exactly once', async () => {
    const page = workbench(), validation = deferred()
    page.metadata.value.permissions.create = true
    page.openCreate()
    page.createForm.value.title = '  New requirement  '
    page.createForm.value.description = '<p onclick="bad()">Draft</p>'
    page.createFormRef.value = { validate: () => validation.promise, getCleanDescription: () => '<p>Draft</p>' }
    const first = page.submitCreate()
    expect(page.creating.value).toBe(true)
    expect(await page.submitCreate()).toBe(false)
    expect(await page.guardLeave({ path: '/other', query: {} })).toBe(false)
    validation.resolve(true)
    expect(await first).toBe(true)
    expect(page.api.createRequirement).toHaveBeenCalledTimes(1)
    expect(page.api.createRequirement.mock.calls[0][0]).toMatchObject({ title: 'New requirement', description: '<p>Draft</p>', project_id: 1 })
    expect(page.createVisible.value).toBe(false)
  })

  it('guards closing or changing detail without blocking query-only restoration', async () => {
    const page = workbench({ detail: '5' })
    page.detailRef.value = { confirmLeave: vi.fn(async () => false) }
    expect(await page.guardLeave({ path: page.route.path, query: {} })).toBe(false)
    expect(await page.guardLeave({ path: page.route.path, query: { detail: '6' } })).toBe(false)
    expect(await page.guardLeave({ path: page.route.path, query: { detail: '5', page: '2' } })).toBe(true)
  })

  it('recalculates neighbors after a candidate disappears and skips it without revisiting IDs', async () => {
    const page = workbench({ detail: '1' })
    let sourceCalls = 0
    page.api.getRequirementNeighbors.mockImplementation(async id => {
      if (id === 1) return { data: { matches: true, next_id: ++sourceCalls === 1 ? 2 : 3 } }
      if (id === 2) throw { response: { status: 404 } }
      return { data: { matches: true } }
    })
    await page.navigateNeighbor('next_id')
    expect(page.router.push).toHaveBeenCalledWith({ query: { detail: '3' } })
    expect(page.api.getRequirementNeighbors.mock.calls.map(([id]) => id)).toEqual([1, 2, 1, 3])
  })

  it('stops at a saved neighbor that no longer matches instead of jumping to an unrelated record', async () => {
    const page = workbench({ detail: '1' })
    page.api.getRequirementNeighbors.mockResolvedValueOnce({ data: { matches: true, next_id: 2 } })
    await page.captureBeforeSave({ id: 1 })
    page.api.getRequirementNeighbors.mockResolvedValue({ data: { matches: false } })
    await page.navigateNeighbor('next_id')
    expect(page.router.push).not.toHaveBeenCalled()
    expect(page.api.getRequirementNeighbors.mock.calls.map(([id]) => id)).toEqual([1, 1, 2])
  })

  it('does not overwrite a dirty detail draft when an inline save refreshes the list', async () => {
    const page = workbench({ detail: '1' })
    const reload = vi.fn()
    page.detailRef.value = { isDirty: true, reload }
    await page.onSaved({ id: 1, project_id: 1 }, true)
    expect(reload).not.toHaveBeenCalled()
    page.detailRef.value.isDirty = false
    await page.onSaved({ id: 1, project_id: 1 }, true)
    expect(reload).toHaveBeenCalledTimes(1)
  })
})

describe('requirement inline editor races', () => {
  function inline(editable = true, field = 'status') {
    const props = reactive({ row: { id: 1, version: '1', status: 'draft', assignee_ids: [1, 2, 3] }, editable, field, statuses: [], members: [] })
    const api = { getRequirement: vi.fn(), updateRequirement: vi.fn(async () => ({ data: {} })) }
    const result = setupLogic('../components/requirements/RequirementInlineCell.vue', {
      ...api, computed, ref, defineProps: () => props, defineEmits: () => vi.fn(),
    }, ['setOpen', 'refreshVersion', 'save', 'opened', 'original', 'conflict'])
    return { ...result, props, api }
  }

  it('ignores an old version refresh after the editor was closed and reopened', async () => {
    const cell = inline(), pending = deferred()
    cell.api.getRequirement.mockReturnValue(pending.promise)
    cell.setOpen(true)
    cell.conflict.value = true
    const loading = cell.refreshVersion()
    expect(await cell.save()).toBeUndefined()
    expect(cell.api.updateRequirement).not.toHaveBeenCalled()
    cell.setOpen(false)
    cell.setOpen(true)
    pending.resolve({ data: { id: 1, version: '99', status: 'done' } })
    await loading
    expect(cell.original.value.version).toBe('1')
  })

  it('allows viewing all linked people without granting write access', async () => {
    const cell = inline(false, 'assignees')
    cell.setOpen(true)
    expect(cell.opened.value).toBe(true)
    await cell.save()
    expect(cell.api.updateRequirement).not.toHaveBeenCalled()
  })
})

describe('local drafts and continuous creation integration', () => {
  it('continues with a fresh request key and only the explicit sprint preset after success', async () => {
    const page=workbench({sprint_ids:'6'});page.metadata.value.permissions.create=true;page.openCreate();page.continuousCreate.value=true
    page.createForm.value={...page.createForm.value,title:'First',description:'Body',status:'testing',priority:'high',sprint_id:9,assignee_ids:[2],tag_ids:[3],custom_values:{risk:'high'}}
    page.createFormRef.value={validate:async()=>true,getCleanDescription:()=>page.createForm.value.description}
    expect(await page.submitCreate()).toBe(true);expect(page.createVisible.value).toBe(true)
    expect(page.createForm.value).toEqual({title:'',description:'',status:'draft',priority:'medium',sprint_id:6,assignee_ids:[],tag_ids:[],custom_values:{}})
    page.createForm.value.title='Second';page.continuousCreate.value=false;await page.submitCreate()
    const requests=page.api.createRequirement.mock.calls.map(([body])=>body)
    expect(requests[0].client_request_id).not.toBe(requests[1].client_request_id);expect(page.createVisible.value).toBe(false)
  })
  it('retains failed input and retry identity across local draft restore and enforces the workflow start', async () => {
    const page=workbench();page.metadata.value={permissions:{create:true},workflow_enabled:true};page.openCreate()
    page.createForm.value={...page.createForm.value,title:'Keep me',description:'text',status:'done',custom_values:{approved:false},owner_id:3,planned_start_date:'2026-12-01'}
    page.createFormRef.value={validate:async()=>true,getCleanDescription:()=>page.createForm.value.description}
    page.api.createRequirement.mockRejectedValueOnce(new Error('offline'))
    expect(await page.submitCreate()).toBe(false);expect(page.createForm.value.title).toBe('Keep me');expect(page.createError.value).toBe('offline')
    expect(page.saveDraft()).toBe(true);page.openDrafts();expect(page.drafts.value).toHaveLength(1)
    const draft=page.drafts.value[0];page.openCreate();page.restoreDraft(draft);expect(page.createForm.value.status).toBe('draft')
    expect(page.createForm.value.custom_values).toEqual({approved:false});await page.submitCreate()
    expect(page.api.createRequirement.mock.calls.map(([body])=>body.client_request_id)).toEqual([draft.request_id,draft.request_id])
    expect(page.api.createRequirement.mock.calls[0][0].status).toBe('draft')
    expect(stateTools.getRequirementDrafts(1,1)).toEqual([])
  })
  it('does not report a committed creation as failed when editor reset fails', async () => {
    const page=workbench();page.metadata.value.permissions.create=true;page.openCreate();page.continuousCreate.value=true;page.createForm.value.title='Created'
    page.createFormRef.value={validate:async()=>true,getCleanDescription:()=>'',resetEditorState:async()=>{throw new Error('editor destroyed')}}
    expect(await page.submitCreate()).toBe(true);expect(page.api.createRequirement).toHaveBeenCalledTimes(1);expect(page.createVisible.value).toBe(false);expect(page.createError.value).toBe('')
  })
  it('does not reload a new project after an old continuous-creation editor reset finishes', async () => {
    const page=workbench(),reset=deferred();page.metadata.value.permissions.create=true;page.openCreate();page.continuousCreate.value=true;page.createForm.value.title='Created'
    const resetEditorState=vi.fn(()=>reset.promise)
    page.createFormRef.value={validate:async()=>true,getCleanDescription:()=>'',resetEditorState}
    const request=page.submitCreate();await flush();expect(resetEditorState).toHaveBeenCalledTimes(1)
    page.route.params.projectId='2';await flush();page.api.getRequirements.mockClear();reset.resolve();expect(await request).toBe(true)
    expect(page.api.getRequirements).not.toHaveBeenCalled()
  })

  it('keeps unsaved content and reports local storage failures', () => {
    const page=workbench();page.openCreate();page.createForm.value.title='Do not lose'
    vi.stubGlobal('localStorage',{getItem:()=>{throw new Error('blocked')},setItem:()=>{throw new Error('blocked')}})
    expect(page.saveDraft()).toBe(false);expect(page.createForm.value.title).toBe('Do not lose')
    page.openDrafts();expect(page.draftError.value).toContain('读取失败')
  })
  it('does not let an old project personal-marker completion reload the current project', async () => {
    const page=workbench(), pending=deferred();page.api.updateRequirementPersonal.mockReturnValue(pending.promise)
    const request=page.togglePersonal({id:5,followed:false},'followed');expect(page.personalSaving.value).toEqual([5])
    page.route.params.projectId='2';await flush();page.api.getRequirements.mockClear()
    pending.resolve({data:{followed:true}});await request;expect(page.api.getRequirements).not.toHaveBeenCalled();expect(page.personalSaving.value).toEqual([])
  })
  it('preserves a tag edit when the server rejects it', async () => {
    const page=workbench();page.authState.user.is_platform_admin=true;page.editingTag.value={id:3,name:'Release',color:'#3366FF'}
    page.api.updateTag.mockRejectedValue({response:{data:{message:'名称已存在'}}});await page.saveTag()
    expect(page.editingTag.value.name).toBe('Release');expect(page.tagError.value).toBe('名称已存在')
  })
})

describe('configuration changes in an open requirement',()=>{
  it('reloads clean details and preserves dirty detail input with a clear notice',()=>{
    const page=workbench({detail:'5'}),reload=vi.fn();page.detailRef.value={isDirty:false,reload}
    page.onConfigurationSaved();expect(reload).toHaveBeenCalledTimes(1)
    page.detailRef.value.isDirty=true;page.onConfigurationSaved();expect(reload).toHaveBeenCalledTimes(1);expect(page.notice.value.text).toContain('未保存内容已保留')
  })
})
