// @vitest-environment jsdom
import { createApp, h, reactive } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { settle } from '../skill-evaluation/testMount'

const mocks = vi.hoisted(() => ({
  getProjectMembers: vi.fn(), addProjectMember: vi.fn(), updateMemberRole: vi.fn(), removeMember: vi.fn(), getUsers: vi.fn(), confirm: vi.fn(), success: vi.fn(), error: vi.fn(),
}))
vi.mock('../../api/member', () => ({ getProjectMembers: mocks.getProjectMembers, addProjectMember: mocks.addProjectMember, updateMemberRole: mocks.updateMemberRole, removeMember: mocks.removeMember }))
vi.mock('../../api/user', () => ({ getUsers: mocks.getUsers }))
vi.mock('element-plus', async importOriginal => ({ ...await importOriginal(), ElMessageBox: { confirm: mocks.confirm }, ElMessage: { success: mocks.success, error: mocks.error } }))
import ProjectMembersPanel from './ProjectMembersPanel.vue'

const mounted = []
const member = (id, role = 'member', username = `用户 ${id}`) => ({ id, user_id: id, project_id: 1, username, role_name: role, created_at: '2026-12-01 10:00:00' })
const button = (root, label) => {
  const found = Array.from(root.querySelectorAll('button')).find(item => item.textContent.trim() === label)
  expect(found).toBeTruthy()
  return found
}
const dialog = () => Array.from(document.body.querySelectorAll('[role="dialog"]')).find(item => item.querySelector('.el-dialog__body')?.textContent.trim())
function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
async function mount(options = {}) {
  const props = reactive({ projectId: 1, canManage: true, ...options })
  const changed = vi.fn()
  const app = createApp({ render: () => h(ProjectMembersPanel, { ...props, onChanged: changed }) })
  app.use(ElementPlus)
  const errors = []
  app.config.errorHandler = error => errors.push(error)
  const container = document.createElement('div')
  document.body.append(container)
  app.mount(container)
  const result = { container, props, changed, errors, dispose: () => { app.unmount(); container.remove() } }
  mounted.push(result)
  await settle()
  return result
}
async function selectUsers(...names) {
  dialog().querySelector('.el-select__wrapper').click()
  await settle()
  for (const name of names) {
    const option = Array.from(document.body.querySelectorAll('.el-select-dropdown__item')).find(item => item.textContent.includes(name))
    expect(option).toBeTruthy()
    option.click()
    await settle()
  }
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  window.matchMedia = vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  Object.values(mocks).forEach(mock => mock.mockReset())
  mocks.getProjectMembers.mockResolvedValue({ data: [member(1, 'owner', '负责人'), member(2, 'admin', '管理员'), member(3, 'member', '测试同学')] })
  mocks.getUsers.mockResolvedValue({ data: [{ id: 3, username: '测试同学' }, { id: 4, username: '新成员甲' }, { id: 5, username: '新成员乙' }] })
  mocks.addProjectMember.mockResolvedValue({ code: 0 })
  mocks.updateMemberRole.mockResolvedValue({ code: 0 })
  mocks.removeMember.mockResolvedValue({ code: 0 })
  mocks.confirm.mockResolvedValue('confirm')
})
afterEach(() => { mounted.splice(0).forEach(page => page.dispose()); document.body.innerHTML = ''; vi.unstubAllGlobals() })

describe('project members settings panel', () => {
  it('renders real members and hides all mutation controls for read-only users', async () => {
    const page = await mount({ canManage: false })
    expect(page.container.textContent).toContain('测试同学')
    expect(page.container.textContent).toContain('当前账号仅可查看成员')
    expect(page.container.textContent).not.toContain('添加成员')
    expect(page.container.textContent).not.toContain('修改角色')
    expect(mocks.getUsers).not.toHaveBeenCalled()
    expect(page.errors).toEqual([])
  })

  it('filters by member or role and protects owner and administrator rows', async () => {
    const page = await mount()
    expect(page.container.querySelector('[data-member-id="1"]').textContent).toContain('受保护角色')
    expect(page.container.querySelector('[data-member-id="2"]').querySelector('button')).toBeNull()
    const search = page.container.querySelector('input[aria-label="搜索成员或角色"]')
    search.value = '测试同学'; search.dispatchEvent(new Event('input')); await settle()
    expect(page.container.querySelectorAll('tbody tr')).toHaveLength(1)
    search.value = '只读'; search.dispatchEvent(new Event('input')); await settle()
    expect(page.container.textContent).toContain('没有匹配的成员')
  })

  it('offers a retry on failed loads and ignores a late prior-project response', async () => {
    const first = deferred()
    mocks.getProjectMembers.mockImplementation(id => id === 1 ? first.promise : Promise.resolve({ data: [member(6, 'viewer', '项目二成员')] }))
    const page = await mount()
    page.props.projectId = 2; await settle()
    first.resolve({ data: [member(7, 'member', '旧项目成员')] }); await settle()
    expect(page.container.textContent).toContain('项目二成员')
    expect(page.container.textContent).not.toContain('旧项目成员')
    mocks.getProjectMembers.mockRejectedValueOnce(new Error('暂时无法加载'))
    button(page.container, '刷新').click(); await settle()
    expect(page.container.textContent).toContain('暂时无法加载')
    button(page.container, '重新加载').click(); await settle()
    expect(page.container.textContent).toContain('项目二成员')
  })

  it('reports partial additions and retains only failed accounts for retry', async () => {
    const page = await mount()
    button(page.container, '添加成员').click(); await settle()
    await selectUsers('新成员甲', '新成员乙')
    mocks.addProjectMember.mockRejectedValueOnce(new Error('失败')).mockResolvedValueOnce({ code: 0 })
    button(dialog(), '添加所选成员').click(); await settle()
    expect(mocks.addProjectMember.mock.calls).toEqual([[{ project_id: 1, user_id: 4, role: 'member' }], [{ project_id: 1, user_id: 5, role: 'member' }]])
    expect(dialog().textContent).toContain('已添加 1 名成员，1 名添加失败')
    expect(page.changed).toHaveBeenCalledTimes(1)
    button(dialog(), '添加所选成员').click(); await settle()
    expect(mocks.addProjectMember).toHaveBeenLastCalledWith({ project_id: 1, user_id: 4, role: 'member' })
    expect(mocks.success).toHaveBeenCalledWith('已添加 1 名成员')
  })

  it('stops a batch when the active project changes during the first request', async () => {
    const first = deferred()
    mocks.addProjectMember.mockReturnValueOnce(first.promise)
    const page = await mount()
    button(page.container, '添加成员').click(); await settle(); await selectUsers('新成员甲', '新成员乙')
    button(dialog(), '添加所选成员').click(); await settle()
    page.props.projectId = 2; await settle()
    first.resolve({ code: 0 }); await settle()
    expect(mocks.addProjectMember).toHaveBeenCalledTimes(1)
    expect(mocks.addProjectMember).toHaveBeenCalledWith({ project_id: 1, user_id: 4, role: 'member' })
    expect(page.changed).not.toHaveBeenCalled()
    expect(mocks.success).not.toHaveBeenCalled()
  })

  it('updates a member role and removes a member only after confirmation', async () => {
    const page = await mount()
    button(page.container.querySelector('[data-member-id="3"]'), '修改角色').click(); await settle()
    Array.from(dialog().querySelectorAll('.el-radio')).find(item => item.textContent.includes('只读用户')).querySelector('input').click(); await settle()
    button(dialog(), '保存角色').click(); await settle()
    expect(mocks.updateMemberRole).toHaveBeenCalledWith(3, { role: 'viewer' })
    mocks.confirm.mockRejectedValueOnce('cancel')
    button(page.container.querySelector('[data-member-id="3"]'), '移除').click(); await settle()
    expect(mocks.removeMember).not.toHaveBeenCalled()
    button(page.container.querySelector('[data-member-id="3"]'), '移除').click(); await settle()
    expect(mocks.removeMember).toHaveBeenCalledWith(3)
    expect(page.changed).toHaveBeenCalledTimes(2)
    expect(page.errors).toEqual([])
  })
})
