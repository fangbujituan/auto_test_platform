// @vitest-environment jsdom
import { createApp, defineComponent, h, inject, provide } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { installComponents, settle as settleVue, Slot } from '../components/skill-evaluation/testMount'

const mocks = vi.hoisted(() => ({ projects: vi.fn(), create: vi.fn(), update: vi.fn(), remove: vi.fn() }))
vi.mock('../api/project', () => ({ getProjects: mocks.projects, createProject: mocks.create, updateProject: mocks.update, deleteProject: mocks.remove, getProjectContext: vi.fn() }))
vi.mock('../components/MainLayout.vue', () => ({ default: { setup: (_, { slots }) => () => h('main', slots.default?.()) } }))
import ProjectList from './ProjectList.vue'

const mounted = []
const dropdownCommand = Symbol('dropdown-command')
async function settle() { await settleVue(); await settleVue(); await settleVue() }
async function mount(projects) {
  mocks.projects.mockResolvedValue({ data: projects })
  const target = { render: () => null }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: '/projects', name: 'ProjectList', component: target },
    { path: '/projects/:projectId', name: 'ProjectDetail', component: target },
    { path: '/projects/:projectId/settings', name: 'ProjectSettings', component: target },
    { path: '/projects/:projectId/members', name: 'ProjectMembers', component: target },
  ] })
  await router.push('/projects'); await router.isReady()
  const app = createApp(ProjectList)
  installComponents(app); app.use(router)
  app.component('ElDropdown', defineComponent({ emits: ['command'], setup: (_, { emit, slots }) => {
    provide(dropdownCommand, command => emit('command', command))
    return () => h('div', [slots.default?.(), slots.dropdown?.()])
  } }))
  app.component('ElDropdownMenu', Slot)
  app.component('ElDropdownItem', defineComponent({ props: ['command'], setup: (props, { slots }) => {
    const command = inject(dropdownCommand)
    return () => h('button', { type: 'button', onClick: () => command(props.command) }, slots.default?.())
  } }))
  const errors = []; app.config.errorHandler = error => errors.push(error)
  const container = document.createElement('div'); document.body.append(container)
  app.mount(container)
  const page = { container, router, errors, dispose: () => { app.unmount(); container.remove() } }
  mounted.push(page); await settle(); return page
}
const project = (id, role, capability) => ({ id, name: `项目 ${id}`, description: '', status: 1, role, can_manage_settings: capability })
const commandLabels = card => Array.from(card.querySelectorAll('.card-menu button')).map(button => button.textContent.trim())

beforeEach(() => { Object.values(mocks).forEach(mock => mock.mockReset()) })
afterEach(() => { mounted.splice(0).forEach(page => page.dispose()); document.body.innerHTML = '' })

describe('project list owner-only settings menu', () => {
  it('restricts settings and members to the capability while preserving existing edit/delete menus', async () => {
    const page = await mount([
      project(1, 'owner', true), project(2, 'owner', undefined), project(3, 'admin', false),
      project(4, 'platform_admin', false), project(5, 'member', false), project(6, 'viewer', false),
      project(7, 'platform_admin', true), project(8, 'owner', 'true'),
    ])
    const cards = page.container.querySelectorAll('.project-card')
    expect(commandLabels(cards[0])).toEqual(['项目设置', '成员管理', '编辑', '删除'])
    for (const index of [1, 2, 3, 7]) expect(commandLabels(cards[index])).toEqual(['编辑', '删除'])
    expect(commandLabels(cards[4])).toEqual([])
    expect(commandLabels(cards[5])).toEqual([])
    expect(commandLabels(cards[6])).toEqual(['项目设置', '成员管理', '编辑', '删除'])
    expect(page.errors).toEqual([])
  })

  it('opens the owner settings page with the selected project scope', async () => {
    const page = await mount([project(12, 'owner', true)])
    const entry = Array.from(page.container.querySelectorAll('.card-menu button')).find(button => button.textContent.trim() === '项目设置')
    entry.click(); await settle()
    expect(page.router.currentRoute.value.name).toBe('ProjectSettings')
    expect(page.router.currentRoute.value.params.projectId).toBe('12')
    expect(page.router.currentRoute.value.query.projectName).toBe('项目 12')
  })
})
