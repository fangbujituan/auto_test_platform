// @vitest-environment jsdom
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
const mocks = vi.hoisted(() => ({ files: { uploadFile: vi.fn(), getFilePolicy: vi.fn() }, projects: vi.fn(), message: { success: vi.fn() },
  api: Object.fromEntries(['createSkill', 'createSkillVersion', 'getSkillOverview', 'getSkillPlans', 'getSkillRun', 'getSkillRuns', 'getSkillRuntimes', 'getSkills', 'getSkillSuites', 'getSkillVersions', 'preflightSkillPlan', 'publishSkillSuite', 'reviewSkillVersion', 'startSkillRun'].map(key => [key, vi.fn()])) }))
vi.mock('../api/files', () => mocks.files)
vi.mock('../api/project', () => ({ getProjects: mocks.projects }))
vi.mock('../api/skillEvaluation', () => mocks.api)
vi.mock('element-plus', () => ({ ElMessage: mocks.message, ElMessageBox: { prompt: vi.fn(), confirm: vi.fn() } }))
vi.mock('../components/MainLayout.vue', async () => { const { h } = await import('vue'); return { default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } } })
vi.mock('../components/skill-evaluation/RunDetail.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/skill-evaluation/SuiteEditor.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/skill-evaluation/PlanComposer.vue', () => ({ default: { render: () => null } }))
import Workbench from './SkillEvaluationWorkbench.vue'
import { mountComponent, settle } from '../components/skill-evaluation/testMount'

const pages = []
async function mount(path = '/evaluations/skill?project_id=1') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/evaluations/skill', name: 'SkillEvaluation', component: Workbench }, { path: '/evaluations/skill/:evaluationId', name: 'SkillEvaluationDetail', component: Workbench }] })
  await router.push(path); await router.isReady()
  const page = { ...mountComponent(Workbench, {}, router), router }; pages.push(page); await settle(); return page
}
beforeEach(() => {
  mocks.files.uploadFile.mockReset().mockResolvedValue({ data: { id: 'uploaded-file' } })
  mocks.files.getFilePolicy.mockReset().mockResolvedValue({ data: { purposes: { skill_package: { maxBytes: 50 * 1024 * 1024, extensions: ['zip'] } } } })
  Object.values(mocks.api).forEach(mock => mock.mockReset().mockResolvedValue({ data: [] }))
  mocks.projects.mockReset().mockResolvedValue({ data: [{ id: 1, name: '项目 A' }, { id: 2, name: '项目 B' }] })
  mocks.api.getSkillOverview.mockResolvedValue({ data: { permissions: { read: true, write: true, execute: true } } })
  mocks.api.getSkillRuntimes.mockResolvedValue({ data: [{ id: 'unconfigured', name: '企业运行器', available: false, releaseCertified: false, unavailableReason: '未配置受控运行器' }] })
})
afterEach(() => pages.splice(0).forEach(page => page.dispose()))

describe('project-scoped Skill workbench', () => {
  it('requires an authorized project before reading any evaluation data', async () => {
    const page = await mount('/evaluations/skill?project_id=999')
    expect(page.container.textContent).toContain('项目不存在或无访问权限')
    expect(mocks.api.getSkills).not.toHaveBeenCalled()
    expect(mocks.api.getSkillRuns).not.toHaveBeenCalled()
  })

  it('shows one actionable permission state and stops resource requests when project access is denied', async () => {
    mocks.api.getSkillOverview.mockRejectedValue({ response: { status: 403, data: { message: '无权访问该项目或执行此操作', reasonCode: 'PROJECT_PERMISSION_DENIED' } } })
    const page = await mount('/evaluations/skill/100?project_id=1')
    expect(page.container.querySelectorAll('[data-access-denied]')).toHaveLength(1)
    expect(page.container.textContent).toContain('检查你的项目角色')
    expect(page.container.textContent).not.toContain('部分数据暂时不可用')
    expect(page.container.textContent).not.toContain('真实运行器尚未就绪')
    expect(page.container.querySelector('[data-table]')).toBeNull()
    for (const name of ['getSkills', 'getSkillSuites', 'getSkillPlans', 'getSkillRuns', 'getSkillRuntimes', 'getSkillRun']) expect(mocks.api[name]).not.toHaveBeenCalled()
    expect(mocks.api.getSkillOverview).toHaveBeenCalledTimes(1)
  })

  it('loads protected resources only after a successful explicit access recheck', async () => {
    mocks.api.getSkillOverview.mockRejectedValueOnce({ response: { status: 403, data: { reasonCode: 'PROJECT_PERMISSION_DENIED' } } })
    mocks.api.getSkills.mockResolvedValue({ data: [{ id: 10, name: '授权后可见资产' }] })
    const page = await mount()
    expect(mocks.api.getSkills).not.toHaveBeenCalled()
    page.container.querySelector('[data-recheck-access]').click(); await settle()
    expect(page.container.querySelector('[data-access-denied]')).toBeNull()
    expect(page.vm.skills.map(skill => skill.name)).toEqual(['授权后可见资产'])
    expect(mocks.api.getSkills).toHaveBeenCalledTimes(1)
  })

  it('does not let a late denial from project A clear authorized project B', async () => {
    let denyA
    mocks.api.getSkillOverview.mockImplementation(project => project === '1'
      ? new Promise((resolve, reject) => { denyA = reject })
      : Promise.resolve({ data: { permissions: { read: true } } }))
    mocks.api.getSkills.mockResolvedValue({ data: [{ id: 20, name: 'B 的授权资产' }] })
    const page = await mount()
    const select = page.container.querySelector('[data-project-select]')
    select.value = '2'; select.dispatchEvent(new Event('change')); await settle()
    denyA({ response: { status: 403, data: { reasonCode: 'PROJECT_PERMISSION_DENIED' } } }); await settle()
    expect(page.vm.projectId).toBe('2')
    expect(page.container.querySelector('[data-access-denied]')).toBeNull()
    expect(page.vm.skills.map(skill => skill.name)).toEqual(['B 的授权资产'])
    expect(mocks.api.getSkills.mock.calls.every(([project]) => project === '2')).toBe(true)
  })

  it('keeps independent sections readable if overview has an infrastructure error', async () => {
    mocks.api.getSkillOverview.mockRejectedValue({ response: { status: 503, data: { message: '运行配置暂不可用', reasonCode: 'PROFILE_CONFIG_INVALID' } } })
    mocks.api.getSkills.mockResolvedValue({ data: [{ id: 10, name: '可读取的资产' }] })
    const page = await mount()
    expect(page.container.querySelector('[data-access-denied]')).toBeNull()
    expect(page.container.textContent).toContain('PROFILE_CONFIG_INVALID')
    expect(page.vm.skills.map(skill => skill.name)).toEqual(['可读取的资产'])
  })

  it('clears cached rows when read access is revoked during a refresh', async () => {
    mocks.api.getSkills.mockResolvedValue({ data: [{ id: 10, name: '先前授权的资产' }] })
    const page = await mount()
    mocks.api.getSkillRuns.mockRejectedValue({ response: { status: 403, data: { reasonCode: 'PROJECT_PERMISSION_DENIED' } } })
    Array.from(page.container.querySelectorAll('button')).find(button => button.textContent === '刷新运行').click(); await settle()
    expect(page.container.querySelector('[data-access-denied]')).not.toBeNull()
    expect(page.vm.skills).toEqual([])
    expect(page.vm.runs).toEqual([])
    expect(page.container.textContent).not.toContain('先前授权的资产')
  })

  it('clears project A immediately and ignores its late response after switching to B', async () => {
    let resolveA
    mocks.api.getSkills.mockImplementation(project => project === '1' ? new Promise(resolve => { resolveA = resolve }) : Promise.resolve({ data: [{ id: 20, name: 'B 的私有资产' }] }))
    const page = await mount()
    const select = page.container.querySelector('[data-project-select]')
    select.value = '2'; select.dispatchEvent(new Event('change')); await settle()
    expect(page.vm.projectId).toBe('2')
    await vi.waitFor(() => expect(page.vm.skills.map(skill => skill.name)).toEqual(['B 的私有资产']))
    resolveA({ data: [{ id: 10, name: 'A 的私有资产' }] }); await settle()
    expect(page.container.textContent).not.toContain('A 的私有资产')
    expect(page.vm.skills.map(skill => skill.name)).toEqual(['B 的私有资产'])
  })

  it('renders server failure and runtime unavailability without filling in demo rows', async () => {
    mocks.api.getSkillRuns.mockRejectedValue({ response: { data: { message: '运行存储暂不可用', reasonCode: 'STORAGE_UNAVAILABLE' } } })
    const page = await mount()
    expect(page.container.textContent).toContain('STORAGE_UNAVAILABLE')
    expect(page.container.textContent).toContain('真实运行器尚未就绪')
    expect(page.vm.runs).toEqual([])
    expect(mocks.api.startSkillRun).not.toHaveBeenCalled()
  })

  it('does not let an older poll restore a running status after the latest response has completed', async () => {
    const page = await mount()
    let resolveFirst, resolveSecond
    mocks.api.getSkillRuns.mockReturnValueOnce(new Promise(resolve => { resolveFirst = resolve })).mockReturnValueOnce(new Promise(resolve => { resolveSecond = resolve }))
    const refresh = Array.from(page.container.querySelectorAll('button')).find(button => button.textContent === '刷新运行')
    refresh.click(); refresh.click(); await settle()
    resolveSecond({ data: [{ id: 1, status: 'completed' }] }); await settle()
    resolveFirst({ data: [{ id: 1, status: 'running' }] }); await settle()
    expect(page.vm.runs[0].status).toBe('completed')
  })

  it('rechecks saved plans using only the accepted API fields and does not execute a blocked plan', async () => {
    mocks.api.preflightSkillPlan.mockResolvedValue({ data: { ready: false, issues: [{ message: '运行器未就绪' }] } })
    const page = await mount()
    page.vm.prepareExistingPlan({ id: 8, name: '计划', skillId: 9, createdAt: 'today', snapshotDigest: 'private', purpose: 'development', skillVersionId: 10, suiteId: 11, runtimeId: 'runner', repeats: 3, scope: ['explicit'], includeWithoutSkill: true, budget: { maxSeconds: 600 } }); await settle()
    expect(mocks.api.preflightSkillPlan.mock.calls[0][1]).not.toHaveProperty('id')
    expect(mocks.api.preflightSkillPlan.mock.calls[0][1]).not.toHaveProperty('snapshotDigest')
    expect(mocks.api.preflightSkillPlan.mock.calls[0][1]).toMatchObject({ skillVersionId: 10, suiteId: 11 })
    await page.vm.executeExistingPlan()
    expect(mocks.api.startSkillRun).not.toHaveBeenCalled()
  })

  async function openUpload(page, name = 'skill.zip') {
    page.vm.openVersionDialog({ id: 10, name: '待验收 Skill' }); await settle()
    chooseVersion(page, name); await settle()
  }
  function chooseVersion(page, name) {
    const input = page.container.querySelector('input[type=file]')
    Object.defineProperty(input, 'files', { configurable: true, value: [new File(['zip bytes'], name)] })
    input.dispatchEvent(new Event('change'))
  }
  function registerVersion(page) { Array.from(page.container.querySelectorAll('button')).find(button => button.textContent === '登记版本').click() }

  it('uploads a zip through the file service, reuses fileId on version failure, and invalidates it on replacement', async () => {
    mocks.api.createSkillVersion.mockRejectedValue(new Error('结构检查未通过'))
    const page = await mount(); await openUpload(page)
    expect(page.container.querySelector('input[type=file]').accept).toBe('.zip')
    expect(page.container.textContent).toContain('50.0 MiB')
    registerVersion(page); await settle()
    expect(mocks.files.uploadFile).toHaveBeenCalledTimes(1)
    expect(mocks.files.uploadFile.mock.calls[0][1]).toMatchObject({ purpose: 'skill_package', projectId: '1' })
    expect(mocks.api.createSkillVersion).toHaveBeenCalledWith('1', 10, { fileId: 'uploaded-file' }, expect.any(AbortSignal))
    expect(page.container.textContent).toContain('结构检查未通过')
    registerVersion(page); await settle(); expect(mocks.files.uploadFile).toHaveBeenCalledTimes(1); expect(mocks.api.createSkillVersion).toHaveBeenCalledTimes(2)
    chooseVersion(page, 'replacement.zip'); await settle(); registerVersion(page); await settle(); expect(mocks.files.uploadFile).toHaveBeenCalledTimes(2)
  })

  it('rejects non-zip files locally and never registers a version when upload fails', async () => {
    const page = await mount(); await openUpload(page, 'skill.tar.gz'); registerVersion(page); await settle()
    expect(mocks.files.uploadFile).not.toHaveBeenCalled(); expect(mocks.api.createSkillVersion).not.toHaveBeenCalled(); expect(page.container.textContent).toContain('仅支持 .zip 格式')
    chooseVersion(page, 'skill.zip'); await settle(); mocks.files.uploadFile.mockRejectedValueOnce(new Error('文件存储不可用')); registerVersion(page); await settle()
    expect(mocks.api.createSkillVersion).not.toHaveBeenCalled(); expect(page.container.textContent).toContain('文件存储不可用')
  })

  it('cancels the upload on project change and never binds its late response to another project', async () => {
    let resolveUpload; mocks.files.uploadFile.mockImplementation(() => new Promise(resolve => { resolveUpload = resolve }))
    const page = await mount(); await openUpload(page); registerVersion(page); await settle()
    const signal = mocks.files.uploadFile.mock.lastCall[1].signal
    await page.router.push('/evaluations/skill?project_id=2'); await settle(); expect(signal.aborted).toBe(true)
    resolveUpload({ data: { id: 'project-A-file' } }); await settle()
    expect(mocks.api.createSkillVersion).not.toHaveBeenCalled(); expect(page.container.querySelector('input[type=file]')).toBeNull()
  })
})
