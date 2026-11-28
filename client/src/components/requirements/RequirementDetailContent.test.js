// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, ref } from 'vue'
import RequirementDetailContent from './RequirementDetailContent.vue'

const api = vi.hoisted(() => ({
  getRequirement: vi.fn(),
  updateRequirement: vi.fn(),
  deleteRequirement: vi.fn(),
}))
const tracking = vi.hoisted(() => ({confirmLeave: vi.fn(), dirty: false, saving: false}))
vi.mock('../../api/requirement', () => api)
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn() },
  ElMessageBox: { confirm: vi.fn().mockResolvedValue('confirm') },
}))
vi.mock('./RequirementForm.vue', () => ({ default: { render: () => null } }))
vi.mock('./RequirementDescription.vue', () => ({ default: { render: () => null } }))
vi.mock('./RequirementActivity.vue', () => ({ default: { render: () => null } }))
vi.mock('./RequirementTracking.vue', () => ({ default: {
  setup(_props, {expose}) { expose({confirmLeave: tracking.confirmLeave, get isDirty() { return tracking.dirty }, get saving() { return tracking.saving }}) },
  render: () => null,
} }))
vi.mock('./RequirementExtensions.vue', () => ({ default: { render: () => null } }))

let app
let host
afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  vi.clearAllMocks()
  tracking.confirmLeave.mockReset(); tracking.dirty = false; tracking.saving = false
})

async function flushUpdates() {
  await Promise.resolve()
  await nextTick()
  await Promise.resolve()
  await nextTick()
}

function record(id = 7, projectId = 3) {
  return { id, project_id: projectId, title: `需求 ${id}`, tags: [], assignee_ids: [], permissions: { read: true, edit: true, delete: true } }
}

function deferred() {
  let resolve
  const promise = new Promise(complete => { resolve = complete })
  return { promise, resolve }
}

function mountDetail(initialProps = {}) {
  const component = ref(null)
  const props = ref({ requirementId: 7, projectId: 3, ...initialProps })
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(RequirementDetailContent, { ...props.value, ref: component }) })
  const slotContainer = defineComponent({ setup: (_props, { slots }) => () => h('div', slots.default?.()) })
  for (const name of ['el-skeleton', 'el-button', 'el-icon', 'el-dropdown-menu', 'el-dropdown-item', 'el-alert']) app.component(name, slotContainer)
  app.component('el-result', defineComponent({
    props: ['title', 'subTitle'],
    setup: props => () => h('div', { class: 'detail-result' }, [props.title, props.subTitle]),
  }))
  app.component('el-dialog', { render: () => null })
  app.component('el-dropdown', defineComponent({
    emits: ['command'],
    setup: (_props, { emit }) => () => h('button', { class: 'delete-command', onClick: () => emit('command', 'delete') }, '删除'),
  }))
  app.mount(host)
  return { component, props }
}

describe('requirement detail loading', () => {
  it('asks the nested manual execution form before closing or navigating away', async () => {
    api.getRequirement.mockResolvedValue({data:record()})
    tracking.dirty = true; tracking.confirmLeave.mockResolvedValue(false)
    const {component} = mountDetail()
    await flushUpdates()
    expect(component.value.isDirty).toBe(true)
    expect(await component.value.confirmLeave()).toBe(false)
    expect(tracking.confirmLeave).toHaveBeenCalledOnce()
  })
  it.each([
    { requirementId: NaN, projectId: 3 },
    { requirementId: 7, projectId: NaN },
    { requirementId: 7, projectId: '' },
    { requirementId: 0, projectId: 3 },
    { requirementId: '1.5', projectId: 3 },
    { requirementId: 7, projectId: 2_147_483_648 },
  ])('does not request invalid detail parameters: %j', async invalidProps => {
    mountDetail(invalidProps)
    await flushUpdates()
    expect(api.getRequirement).not.toHaveBeenCalled()
    expect(host.querySelector('.detail-result')?.textContent).toContain('需求地址无效')
  })

  it('normalizes valid string IDs before requesting detail', async () => {
    api.getRequirement.mockResolvedValue({ data: record() })
    const onLoaded = vi.fn()
    mountDetail({ requirementId: '7', projectId: '3', onLoaded })
    await flushUpdates()
    expect(api.getRequirement).toHaveBeenCalledWith(7, { params: { project_id: 3 }, signal: expect.any(AbortSignal), silentError: true })
    expect(onLoaded).toHaveBeenCalledWith(record())
  })

  it('invalidates an in-flight request when the project becomes invalid', async () => {
    const pending = deferred()
    api.getRequirement.mockReturnValue(pending.promise)
    const onLoaded = vi.fn()
    const { props } = mountDetail({ onLoaded })
    const signal = api.getRequirement.mock.calls[0][1].signal
    props.value.projectId = NaN
    await flushUpdates()
    expect(signal.aborted).toBe(true)
    expect(api.getRequirement).toHaveBeenCalledTimes(1)
    pending.resolve({ data: record() })
    await flushUpdates()
    expect(onLoaded).not.toHaveBeenCalled()
    expect(host.querySelector('.detail-result')?.textContent).toContain('需求地址无效')
    expect(host.querySelector('.detail-title')).toBeNull()
  })

  it('keeps the latest detail when requests complete in reverse order', async () => {
    const first = deferred()
    const second = deferred()
    api.getRequirement.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const onLoaded = vi.fn()
    const { props } = mountDetail({ onLoaded })
    const firstSignal = api.getRequirement.mock.calls[0][1].signal
    props.value.requirementId = 8
    await flushUpdates()
    expect(firstSignal.aborted).toBe(true)
    second.resolve({ data: record(8) })
    await flushUpdates()
    first.resolve({ data: record(7) })
    await flushUpdates()
    expect(onLoaded).toHaveBeenCalledTimes(1)
    expect(onLoaded).toHaveBeenCalledWith(record(8))
    expect(host.querySelector('.detail-title')?.textContent).toBe('需求 8')
  })

  it('aborts on unmount and ignores late results and reload calls', async () => {
    const pending = deferred()
    api.getRequirement.mockReturnValue(pending.promise)
    const onLoaded = vi.fn()
    const { component } = mountDetail({ onLoaded })
    const reload = component.value.reload
    const signal = api.getRequirement.mock.calls[0][1].signal
    app.unmount()
    app = null
    pending.resolve({ data: record() })
    await flushUpdates()
    await reload()
    expect(signal.aborted).toBe(true)
    expect(onLoaded).not.toHaveBeenCalled()
    expect(api.getRequirement).toHaveBeenCalledTimes(1)
  })
})

describe('requirement detail deletion', () => {
  it('allows the parent to leave immediately from the successful deletion event', async () => {
    api.getRequirement.mockResolvedValue({ data: record() })
    api.deleteRequirement.mockResolvedValue({ code: 0 })
    let mayLeave
    let component
    const onDeleted = vi.fn(() => { mayLeave = component.value.confirmLeave() })
    ;({ component } = mountDetail({ onDeleted }))
    await flushUpdates()
    host.querySelector('.delete-command').click()
    await flushUpdates()
    expect(api.deleteRequirement).toHaveBeenCalledWith(7, { silentError: true })
    expect(onDeleted).toHaveBeenCalledWith(7)
    await expect(mayLeave).resolves.toBe(true)
  })
})
