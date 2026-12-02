// @vitest-environment jsdom
import { createApp, nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({ files: { uploadFile: vi.fn(), getFilePolicy: vi.fn() }, projects: vi.fn(),
  api: Object.fromEntries(['createSkill', 'createSkillVersion', 'getSkillOverview', 'getSkillPlans', 'getSkillRun', 'getSkillRuns', 'getSkillRuntimes', 'getSkills', 'getSkillSuites', 'getSkillVersions', 'preflightSkillPlan', 'publishSkillSuite', 'reviewSkillVersion', 'startSkillRun'].map(key => [key, vi.fn()])) }))
vi.mock('../api/files', () => mocks.files)
vi.mock('../api/project', () => ({ getProjects: mocks.projects }))
vi.mock('../api/skillEvaluation', () => mocks.api)
vi.mock('../api/auth', () => ({ logout: vi.fn() }))
import Workbench from './SkillEvaluationWorkbench.vue'
import App from '../App.vue'
import { authState } from '../stores/auth'

let app, container
beforeEach(() => {
  mocks.files.uploadFile.mockReset().mockResolvedValue({ data: { id: 'uploaded-file' } })
  mocks.files.getFilePolicy.mockReset().mockResolvedValue({ data: { purposes: { skill_package: { maxBytes: 50 * 1024 * 1024, extensions: ['zip'] } } } })
  authState.user = { id: 1, username: 'authorized-render-test' }
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  window.matchMedia = vi.fn().mockImplementation(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  Object.values(mocks.api).forEach(mock => mock.mockReset().mockResolvedValue({ data: [], total: 0 }))
  mocks.projects.mockResolvedValue({ data: [{ id: 1, name: '授权项目' }] })
  mocks.api.getSkillOverview.mockResolvedValue({ data: { skills: 1, suites: 0, plans: 0, activeRuns: 0, permissions: { read: true, write: true, execute: true, review: false } } })
  mocks.api.getSkills.mockResolvedValue({ data: [{ id: 1, name: '真实组件测试资产', latestVersion: null }], total: 1 })
  mocks.api.getSkillRuntimes.mockResolvedValue({ data: [{ id: 'unconfigured', name: '待配置环境', available: false, releaseCertified: false }] })
})
afterEach(() => { app?.unmount(); container?.remove(); authState.user = null; vi.unstubAllGlobals() })

it.each([['workbench', Workbench], ['full application shell', App]])('renders authorized project with the real %s and Element Plus, without hidden render failures', async (_, component) => {
  const errors = []
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/evaluations/skill', name: 'SkillEvaluation', component: Workbench, meta: { evaluationType: 'skill' } }] })
  await router.push('/evaluations/skill?project_id=1'); await router.isReady()
  app = createApp(component)
  app.use(router); app.use(ElementPlus)
  app.config.errorHandler = error => errors.push(error)
  container = document.createElement('div'); document.body.append(container)
  app.mount(container)
  await vi.waitFor(() => expect(mocks.api.getSkills).toHaveBeenCalledTimes(1))
  for (let i = 0; i < 10; i++) await nextTick()
  expect(errors.map(error => error.message)).toEqual([])
  expect(container.querySelector('.main-layout')).not.toBeNull()
  expect(container.querySelector('h1')?.textContent).toBe('Skill 测评工作台')
  expect(container.textContent).toContain('真实组件测试资产')
  expect(container.textContent).toContain('已加载 1 / 1 条')
  const suitesTab = Array.from(container.querySelectorAll('[role="tab"]')).find(tab => tab.textContent.includes('用例集'))
  expect(suitesTab).toBeDefined()
  suitesTab.click(); await nextTick(); await nextTick()
  expect(errors.map(error => error.message)).toEqual([])
  expect(container.textContent).toContain('已加载 0 / 0 条')
})
