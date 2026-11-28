// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import { ElButton, ElOption, ElPopover, ElSelect } from 'element-plus'
import RequirementInlineCell from './RequirementInlineCell.vue'

const api = vi.hoisted(() => ({ getRequirement: vi.fn(), updateRequirement: vi.fn() }))
vi.mock('../../api/requirement', () => api)

let app, host
const row = { id: 7, project_id: 3, title: '需求 7', version: 'ATP000007:2', status: 'draft', priority: 'medium', assignee_ids: [1], assignees: [{ id: 1, username: 'Alice' }] }
const flush = async (delay = 0) => {
  await nextTick()
  await new Promise(resolve => setTimeout(resolve, delay))
  await nextTick()
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  api.getRequirement.mockReset()
  api.updateRequirement.mockReset().mockImplementation(async (_id, changes) => ({ data: { ...row, ...changes, version: 'ATP000007:3' } }))
})
afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  document.querySelectorAll('[id^="el-popper-container-"]').forEach(element => element.remove())
  vi.unstubAllGlobals()
})

async function mount(field = 'status') {
  const saved = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(RequirementInlineCell, {
    row, field, editable: true, onSaved: saved,
    statuses: [{ value: 'draft', label: '草稿' }, { value: 'approved', label: '已评审' }],
    priorities: [{ value: 'medium', label: '普通' }, { value: 'high', label: '高' }],
    members: [{ user_id: 1, username: 'Alice' }, { user_id: 2, username: 'Bob' }, { user_id: 3, username: 'Carol' }],
  }) })
  for (const component of [ElButton, ElOption, ElPopover, ElSelect]) app.component(component.name, component)
  app.mount(host)
  await flush()
  return { saved }
}

function click(element) {
  expect(element).toBeTruthy()
  element.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }))
  element.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))
  element.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, button: 0 }))
  element.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, detail: 1 }))
}
function popover() { return document.querySelector('.inline-editor')?.closest('.el-popper') }
function expectOpen() {
  expect(popover()?.getAttribute('aria-hidden')).toBe('false')
  expect(popover()?.style.display).not.toBe('none')
}
async function open() {
  click(host.querySelector('.cell-value'))
  await flush(260)
  expectOpen()
}
async function choose(label) {
  if (!document.querySelector('.el-select-dropdown') || document.querySelector('.el-select-dropdown')?.closest('.el-popper')?.style.display === 'none') {
    click(document.querySelector('.inline-editor .el-select__wrapper'))
    await flush(20)
  }
  click([...document.querySelectorAll('.el-select-dropdown__item')].find(option => option.textContent.trim() === label))
  await flush(260)
}
function saveButton() { return [...document.querySelectorAll('.inline-actions button')].find(button => button.textContent.trim() === '保存') }

describe('requirement inline editing with real Element Plus popovers', () => {
  it.each(['status', 'priority', 'assignees'])('keeps the %s editor open after clicking its reference', async field => {
    await mount(field)
    await open()
    expect(api.updateRequirement).not.toHaveBeenCalled()
  })

  it.each([
    ['status', '已评审', 'approved'],
    ['priority', '高', 'high'],
  ])('keeps the editor open after selecting a %s and saves only on confirmation', async (field, label, value) => {
    const { saved } = await mount(field)
    await open()
    await choose(label)
    expectOpen()
    expect(api.updateRequirement).not.toHaveBeenCalled()
    click(saveButton())
    await flush(260)
    expect(api.updateRequirement).toHaveBeenCalledWith(7, { [field]: value, version: row.version }, { silentError: true })
    expect(saved).toHaveBeenCalledOnce()
    expect(popover()?.getAttribute('aria-hidden')).toBe('true')
  })

  it('keeps the people editor open while selecting multiple members and saves the selection', async () => {
    const { saved } = await mount('assignees')
    await open()
    await choose('Bob')
    expectOpen()
    await choose('Carol')
    expectOpen()
    expect(api.updateRequirement).not.toHaveBeenCalled()
    click(saveButton())
    await flush(260)
    expect(api.updateRequirement).toHaveBeenCalledWith(7, { assignee_ids: [1, 2, 3], version: row.version }, { silentError: true })
    expect(saved).toHaveBeenCalledOnce()
  })

  it('closes when clicking outside without saving a draft', async () => {
    await mount()
    await open()
    click(document.body)
    await flush(260)
    expect(popover()?.getAttribute('aria-hidden')).toBe('true')
    expect(api.updateRequirement).not.toHaveBeenCalled()
  })
})
