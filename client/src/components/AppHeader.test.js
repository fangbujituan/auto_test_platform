// @vitest-environment jsdom
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
vi.mock('../api/auth', () => ({ logout: vi.fn() }))
vi.mock('../api/project', () => ({ getProjects: vi.fn() }))
vi.mock('../stores/auth', () => ({ authState: { user: { username: 'tester' } } }))
vi.mock('element-plus', () => ({ ElMessage: { success: vi.fn() }, ElMessageBox: { confirm: vi.fn() } }))
import AppHeader from './AppHeader.vue'
import { mountComponent, settle } from './skill-evaluation/testMount'
const pages = []
afterEach(() => pages.splice(0).forEach(page => page.dispose()))

describe('Skill navigation project context', () => {
  it('opens the file center with the active project scope', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/projects/:projectId', component: { render: () => null } },
      { path: '/files', name: 'Files', component: { render: () => null } },
    ] })
    await router.push('/projects/12')
    const page = mountComponent(AppHeader, { showProjectSwitcher: false }, router); pages.push(page); await settle()
    Array.from(page.container.querySelectorAll('button')).find(button => button.textContent.includes('文件中心')).click(); await settle()
    expect(router.currentRoute.value.name).toBe('Files'); expect(router.currentRoute.value.query).toEqual({ project_id: '12' })
  })
  it.each(['/projects/12', '/evaluations/skill/9?project_id=12'])('retains the current project when entering the Skill workbench from %s', async path => {
    const router = createRouter({ history: createMemoryHistory(), routes: [
      { path: '/projects/:projectId', component: { render: () => null } },
      { path: '/evaluations/skill', name: 'SkillEvaluation', component: { render: () => null } },
      { path: '/evaluations/skill/:evaluationId', component: { render: () => null } },
    ] })
    await router.push(path)
    const page = mountComponent(AppHeader, { showProjectSwitcher: false }, router); pages.push(page)
    await settle()
    Array.from(page.container.querySelectorAll('button')).find(button => button.textContent.includes('skill测评')).click()
    await settle()
    expect(router.currentRoute.value.name).toBe('SkillEvaluation')
    expect(router.currentRoute.value.query).toEqual({ project_id: '12' })
    expect(router.currentRoute.value.params).toEqual({})
  })
})
