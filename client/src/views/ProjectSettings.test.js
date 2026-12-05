// @vitest-environment jsdom
import { createApp, h } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { settle as settleVue } from '../components/skill-evaluation/testMount'

const mocks = vi.hoisted(() => ({ get: vi.fn(), update: vi.fn(), remove: vi.fn(), confirm: vi.fn(), success: vi.fn(), error: vi.fn(), info: vi.fn(), envMayClose: vi.fn(), envDirty: false }))
vi.mock('../api/project', () => ({ getProjectSettings: mocks.get, updateProjectSettings: mocks.update, deleteProject: mocks.remove }))
vi.mock('../components/MainLayout.vue', () => ({ default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } }))
vi.mock('../components/ProjectSidebar.vue', () => ({ default: { props: ['projectId', 'projectName', 'activeModule'], setup: props => () => h('aside', { 'data-project-sidebar': props.projectId, 'data-module': props.activeModule }, props.projectName) } }))
vi.mock('../components/EnvironmentManager.vue', () => ({ default: { setup: (_, { emit, expose }) => {
  expose({ mayClose: mocks.envMayClose, get hasUnsavedChanges() { return mocks.envDirty } })
  return () => h('button', { 'data-environment-changed': '', onClick: () => emit('env-changed') }, '模拟环境变更')
} } }))
vi.mock('../components/project-settings/ProjectMembersPanel.vue', () => ({ default: { props: ['projectId', 'canManage'], setup: props => () => h('section', { 'data-members-project': props.projectId, 'data-can-manage': props.canManage }, '成员面板') } }))
vi.mock('element-plus', async importOriginal => ({ ...await importOriginal(), ElMessageBox: { confirm: mocks.confirm }, ElMessage: { success: mocks.success, error: mocks.error, info: mocks.info } }))
import ProjectSettings from './ProjectSettings.vue'

function snapshot(id = 1, extra = {}) {
  return {
    project: { id, name: `测试项目 ${id}`, description: '项目简介', status: 1, created_at: '2026-12-01 12:30:00', updated_at: '2026-12-05 12:30:00' },
    settings: { revision: 7, icon: 'folder', color: '#6366f1', default_environment_id: 2, request_timeout: 30, follow_redirects: false },
    permissions: { manage: true, delete: true },
    stats: { apis: 18, requirements: 9, test_cases: 12, bugs: 3, members: 4, environments: 1 },
    environments: [{ id: 2, name: '测试环境' }],
    ...extra,
  }
}
const mounted = []
async function settle() { await settleVue(); await settleVue(); await settleVue() }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
function buttons(root, label) { return Array.from(root.querySelectorAll('button')).filter(button => button.textContent.trim() === label) }
function click(root, label) { const button = buttons(root, label)[0]; expect(button).toBeTruthy(); button.click() }
async function edit(page, selector, value) {
  const input = page.container.querySelector(selector)
  expect(input).toBeTruthy()
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.dispatchEvent(new Event('change', { bubbles: true }))
  await settle()
}
async function mount(path = '/projects/1/settings') {
  const target = { render: () => h('div', '目标页面') }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:projectId/settings', name: 'ProjectSettings', component: ProjectSettings },
    { path: '/projects', name: 'ProjectList', component: target },
    { path: '/projects/:projectId', name: 'ProjectDetail', component: target },
    { path: '/projects/:projectId/requirements', name: 'RequirementManagement', component: target },
    { path: '/projects/:projectId/test-cases', name: 'TestCaseManagement', component: target },
    { path: '/projects/:projectId/bugs', name: 'BugManagementNew', component: target },
    { path: '/files', name: 'Files', component: target },
  ] })
  await router.push(path); await router.isReady()
  const app = createApp({ render: () => h(RouterView) })
  app.use(router); app.use(ElementPlus)
  const container = document.createElement('div'); document.body.append(container)
  const errors = []; app.config.errorHandler = error => errors.push(error)
  app.mount(container)
  const page = { container, router, errors, dispose: () => { app.unmount(); container.remove() } }
  mounted.push(page); await settle(); return page
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  window.matchMedia = vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  Object.values(mocks).forEach(mock => mock?.mockReset?.())
  mocks.envDirty = false
  mocks.envMayClose.mockResolvedValue(true)
  mocks.get.mockImplementation(id => Promise.resolve({ data: snapshot(Number(id)) }))
  mocks.update.mockImplementation((id, payload) => {
    const saved = snapshot(Number(id))
    Object.assign(saved.project, { name: payload.name ?? saved.project.name, description: payload.description ?? saved.project.description, status: payload.status ?? saved.project.status })
    Object.assign(saved.settings, payload.settings, { revision: payload.revision + 1 })
    return Promise.resolve({ data: saved })
  })
  mocks.confirm.mockResolvedValue('confirm')
  mocks.remove.mockResolvedValue({ code: 0 })
})
afterEach(() => { mounted.splice(0).forEach(page => page.dispose()); document.body.innerHTML = ''; vi.unstubAllGlobals() })

describe('project settings with real router and Element Plus', () => {
  it('loads a project snapshot and renders settings, resources, and the correct sidebar', async () => {
    const page = await mount()
    expect(mocks.get).toHaveBeenCalledWith('1')
    expect(page.container.querySelector('[data-project-sidebar="1"]').getAttribute('data-module')).toBe('settings')
    expect(page.container.querySelector('#project-settings-name').value).toBe('测试项目 1')
    expect(page.container.querySelector('#project-settings-description').value).toBe('项目简介')
    expect(Array.from(page.container.querySelectorAll('.resource-stats strong')).map(item => item.textContent)).toEqual(['18', '9', '12', '3'])
    expect(buttons(page.container, '保存设置')[0].disabled).toBe(true)
    click(page.container, '环境与变量'); await settle()
    expect(page.router.currentRoute.value.query.tab).toBe('environments')
    expect(page.container.querySelector('.environment-card').textContent).toContain('测试环境')
    click(page.container, '成员与权限'); await settle()
    expect(page.container.querySelector('[data-members-project="1"]').getAttribute('data-can-manage')).toBe('true')
    expect(page.errors).toEqual([])
  })

  it('saves basic information with revision and shared execution settings, then updates the project name', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', '  新的项目名称  ')
    await edit(page, '#project-settings-description', '新的协作约定')
    click(page.container, '保存设置'); await settle()
    expect(mocks.update).toHaveBeenCalledWith('1', {
      revision: 7, name: '新的项目名称', description: '新的协作约定',
      settings: { icon: 'folder', color: '#6366f1', default_environment_id: 2, request_timeout: 30, follow_redirects: false },
    })
    expect(page.container.querySelector('#project-settings-name').value).toBe('新的项目名称')
    expect(page.router.currentRoute.value.query.projectName).toBe('新的项目名称')
    expect(page.container.textContent).toContain('所有设置已保存')
    expect(mocks.success).toHaveBeenCalledWith('项目设置已保存')
    expect(page.errors).toEqual([])
  })

  it('validates a blank name and missing timeout before submitting', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', ' ')
    click(page.container, '保存设置'); await settle()
    expect(page.container.textContent).toContain('项目名称应为 2–100 个字符')
    expect(mocks.update).not.toHaveBeenCalled()
    await edit(page, '#project-settings-name', '有效项目')
    click(page.container, '接口执行'); await settle()
    await edit(page, '#project-request-timeout', '')
    click(page.container, '保存设置'); await settle()
    expect(page.container.textContent).toContain('请求超时应为 1–300 之间的整数')
    expect(mocks.update).not.toHaveBeenCalled()
  })

  it('retains a draft on conflict and asks before reloading the latest settings', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', '我的未保存名称')
    mocks.update.mockRejectedValueOnce({ response: { status: 409, data: { message: 'revision conflict' } } })
    click(page.container, '保存设置'); await settle()
    expect(page.container.textContent).toContain('你的修改已保留')
    expect(page.container.querySelector('#project-settings-name').value).toBe('我的未保存名称')
    expect(buttons(page.container, '保存设置')[0].disabled).toBe(false)
    mocks.confirm.mockRejectedValueOnce('cancel')
    click(page.container, '重新加载最新设置'); await settle()
    expect(mocks.get).toHaveBeenCalledTimes(1)
    expect(page.container.querySelector('#project-settings-name').value).toBe('我的未保存名称')
    click(page.container, '重新加载最新设置'); await settle()
    expect(mocks.get).toHaveBeenCalledTimes(2)
    expect(page.container.querySelector('#project-settings-name').value).toBe('测试项目 1')
  })

  it('redirects a rejected settings read without displaying the module contents', async () => {
    mocks.get.mockRejectedValue({ response: { status: 403, data: { message: '仅项目负责人可访问项目设置' } } })
    const page = await mount()
    expect(page.router.currentRoute.value.name).toBe('ProjectDetail')
    expect(page.container.querySelector('#project-settings-name')).toBeNull()
    expect(buttons(page.container, '保存设置')).toHaveLength(0)
    expect(page.container.querySelector('.settings-navigation')).toBeNull()
    expect(mocks.update).not.toHaveBeenCalled()
  })

  it('ignores a delayed snapshot when the same route component switches projects', async () => {
    const first = deferred()
    mocks.get.mockImplementation(id => id === '1' ? first.promise : Promise.resolve({ data: snapshot(2) }))
    const page = await mount()
    await page.router.push('/projects/2/settings'); await settle()
    expect(page.container.querySelector('#project-settings-name').value).toBe('测试项目 2')
    first.resolve({ data: snapshot(1) }); await settle()
    expect(page.container.querySelector('#project-settings-name').value).toBe('测试项目 2')
    expect(page.container.querySelector('[data-project-sidebar="2"]').textContent).toBe('测试项目 2')
    expect(page.errors).toEqual([])
  })

  it('keeps drafts while changing tabs and blocks project changes or leaving until discard is confirmed', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', '草稿名称')
    click(page.container, '接口执行'); await settle()
    expect(mocks.confirm).not.toHaveBeenCalled()
    expect(page.container.textContent).toContain('有未保存的修改')
    mocks.confirm.mockRejectedValueOnce('cancel')
    await page.router.push('/projects/2/settings'); await settle()
    expect(page.router.currentRoute.value.params.projectId).toBe('1')
    expect(mocks.get).toHaveBeenCalledTimes(1)
    mocks.confirm.mockRejectedValueOnce('cancel')
    await page.router.push('/projects'); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectSettings')
    click(page.container, '基本设置'); await settle()
    expect(page.container.querySelector('#project-settings-name').value).toBe('草稿名称')
    await page.router.push('/projects'); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectList')
    expect(mocks.confirm).toHaveBeenCalledTimes(3)
  })

  it('retries a failed GET without showing stale project details', async () => {
    mocks.get.mockRejectedValueOnce(new Error('服务暂不可用'))
    const page = await mount()
    expect(page.container.textContent).toContain('服务暂不可用')
    expect(page.container.querySelector('#project-settings-name')).toBeNull()
    click(page.container, '重新加载'); await settle()
    expect(page.container.querySelector('#project-settings-name').value).toBe('测试项目 1')
  })

  it('clears a deleted default environment while preserving other drafts and their revision', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', '环境删除期间的草稿')
    const latest = snapshot(1, { environments: [] })
    latest.settings.default_environment_id = null
    mocks.get.mockResolvedValueOnce({ data: latest })
    page.container.querySelector('[data-environment-changed]').click(); await settle()
    expect(page.container.querySelector('#project-settings-name').value).toBe('环境删除期间的草稿')
    click(page.container, '保存设置'); await settle()
    expect(mocks.update).toHaveBeenCalledWith('1', expect.objectContaining({ revision: 7, name: '环境删除期间的草稿', settings: expect.objectContaining({ default_environment_id: null }) }))
    expect(mocks.info).toHaveBeenCalledWith('默认环境已被删除，已切换为不使用环境')
  })

  it('guards route changes and refreshes while the environment editor has unsaved changes', async () => {
    const page = await mount('/projects/1/settings?tab=environments')
    click(page.container, '管理环境与变量'); await settle()
    mocks.envDirty = true
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    mocks.envMayClose.mockResolvedValueOnce(false)
    await page.router.push('/projects'); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectSettings')
    expect(mocks.envMayClose).toHaveBeenCalledTimes(1)
    await page.router.push('/projects'); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectList')
  })

  it('shows the duplicate-name error without claiming a concurrent edit', async () => {
    const page = await mount()
    await edit(page, '#project-settings-name', '重复项目名称')
    mocks.update.mockRejectedValueOnce({ response: { status: 409, data: { field: 'name', message: '项目名称已存在，请使用其他名称' } } })
    click(page.container, '保存设置'); await settle()
    expect(page.container.textContent).toContain('项目名称已存在，请使用其他名称')
    expect(page.container.textContent).not.toContain('设置已被其他成员更新')
  })
})
