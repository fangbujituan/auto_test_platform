// @vitest-environment jsdom
import { createApp, h, nextTick, reactive } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { settle as settleVue } from './skill-evaluation/testMount'

const mocks = vi.hoisted(() => ({ context: vi.fn() }))
vi.mock('../api/project', () => ({ getProjectContext: mocks.context }))
import ProjectSidebar from './ProjectSidebar.vue'

const mounted = []
async function settle() { await settleVue(); await settleVue(); await settleVue() }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done }); return { promise, resolve } }
async function mount() {
  const target = { render: () => null }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects/:projectId', name: 'ProjectDetail', component: target },
    { path: '/projects/:projectId/settings', name: 'ProjectSettings', component: target },
    { path: '/projects/:projectId/requirements', name: 'RequirementManagement', component: target },
  ] })
  await router.push('/projects/1'); await router.isReady()
  const props = reactive({ projectId: '1', projectName: '项目一', activeModule: 'api' })
  const app = createApp({ render: () => h(ProjectSidebar, props) })
  app.use(router); app.use(ElementPlus)
  const errors = []; app.config.errorHandler = error => errors.push(error)
  const container = document.createElement('div'); document.body.append(container)
  app.mount(container)
  const page = { container, router, props, errors, dispose: () => { app.unmount(); container.remove() } }
  mounted.push(page); await settle(); return page
}
const entry = page => Array.from(page.container.querySelectorAll('.el-menu-item')).find(item => item.textContent.includes('项目设置'))

beforeEach(() => {
  mocks.context.mockReset().mockResolvedValue({ data: { can_manage_settings: false, default_environment_id: null } })
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('localStorage', { getItem: vi.fn(() => null), setItem: vi.fn() })
  window.matchMedia = vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
})
afterEach(() => { mounted.splice(0).forEach(page => page.dispose()); document.body.innerHTML = ''; vi.unstubAllGlobals() })

describe('project sidebar owner-only settings entry', () => {
  it('shows and navigates to project settings only when context explicitly permits management', async () => {
    mocks.context.mockResolvedValue({ data: { can_manage_settings: true } })
    const page = await mount()
    expect(mocks.context.mock.calls[0][0]).toBe('1')
    expect(entry(page)).toBeTruthy()
    entry(page).click(); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectSettings')
    expect(page.router.currentRoute.value.params.projectId).toBe('1')
    expect(page.router.currentRoute.value.query.projectName).toBe('项目一')
    expect(page.errors).toEqual([])
  })

  it.each([
    { role: 'member', can_manage_settings: false },
    { role: 'viewer', can_manage_settings: false },
    { role: 'admin', can_manage_settings: false },
    { role: 'platform_admin', can_manage_settings: false },
    { role: 'owner' },
    { can_manage_settings: 'true' },
  ])('hides settings unless the server grants the exact boolean capability: %j', async context => {
    mocks.context.mockResolvedValue({ data: context })
    const page = await mount()
    expect(entry(page)).toBeUndefined()
    expect(page.container.textContent).toContain('接口管理')
    expect(page.container.textContent).toContain('需求管理')
    expect(page.errors).toEqual([])
  })

  it('hides the entry while loading and after an inaccessible context fails', async () => {
    const pending = deferred()
    mocks.context.mockReturnValueOnce(pending.promise)
    const page = await mount()
    expect(entry(page)).toBeUndefined()
    pending.resolve({ data: { can_manage_settings: true } }); await settle()
    expect(entry(page)).toBeTruthy()
    mocks.context.mockRejectedValueOnce(new Error('没有项目权限'))
    page.props.projectId = '2'; await settle()
    expect(entry(page)).toBeUndefined()
    expect(page.errors).toEqual([])
  })

  it('clears prior permissions immediately on project changes and ignores late responses', async () => {
    const second = deferred()
    const third = deferred()
    mocks.context.mockImplementation(id => id === '1' ? Promise.resolve({ data: { can_manage_settings: true } }) : id === '2' ? second.promise : third.promise)
    const page = await mount()
    expect(entry(page)).toBeTruthy()
    page.props.projectId = '2'; page.props.projectName = '项目二'; await nextTick()
    expect(entry(page)).toBeUndefined()
    page.props.projectId = '3'; page.props.projectName = '项目三'; await settle()
    third.resolve({ data: { can_manage_settings: false } }); await settle()
    second.resolve({ data: { can_manage_settings: true } }); await settle()
    expect(entry(page)).toBeUndefined()
    expect(mocks.context.mock.calls.map(call => call[0])).toEqual(['1', '2', '3'])
  })
})
