// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
const api = vi.hoisted(() => ({ getSkillVersions: vi.fn(), preflightSkillPlan: vi.fn(), createSkillPlan: vi.fn(), startSkillRun: vi.fn() }))
vi.mock('../../api/skillEvaluation', () => api)
import PlanComposer from './PlanComposer.vue'
import { mountComponent, settle } from './testMount'

const pages = []
async function mount(initialOverrides = {}) {
  const page = mountComponent(PlanComposer, { projectId: '1', skills: [{ id: 1, name: '导出' }], suites: [{ id: 2, name: '验收', revision: 1, status: 'published' }], runtimes: [{ id: 'real', name: '真实组合', available: true, releaseCertified: false }], initialPlan: { name: '发布验证', skillId: 1, skillVersionId: 3, suiteId: 2, runtimeId: 'real', purpose: 'development', repeats: 3, scope: ['explicit'], budget: { maxSeconds: 600 }, ...initialOverrides } })
  pages.push(page); await settle(); return page
}
beforeEach(() => {
  Object.values(api).forEach(mock => mock.mockReset())
  api.getSkillVersions.mockResolvedValue({ data: [{ id: 3, version: 1, digest: 'a'.repeat(64) }] })
  api.preflightSkillPlan.mockResolvedValue({ data: { ready: true, estimatedUnits: 6, checks: [{ code: 'READY', status: 'passed', message: '已通过执行条件检查' }] } })
  api.createSkillPlan.mockResolvedValue({ data: { id: 7 } })
  api.startSkillRun.mockResolvedValue({ data: { id: 9, status: 'queued' } })
})
afterEach(() => pages.splice(0).forEach(page => page.dispose()))

describe('plan execution guard and failure handling', () => {
  it('sends exact plan-wide budget fields while preserving an existing cost policy', async () => {
    const page = await mount({ budget: { maxSeconds: 600, maxTurns: 240, maxToolCalls: 3600, maxTokens: 400000, maxCost: 12.5, hardCostLimit: false } })
    page.vm.form.maxSeconds = 7200
    page.vm.form.maxTurns = 1200
    page.vm.form.maxToolCalls = 20000
    page.vm.form.maxTokens = 800000
    await page.vm.checkPlan(); await settle()
    const expected = { name: '发布验证 · 新计划', skillVersionId: 3, suiteId: 2, runtimeId: 'real', purpose: 'development', repeats: 3, includeWithoutSkill: true, scope: ['explicit'], budget: { maxSeconds: 7200, maxTurns: 1200, maxToolCalls: 20000, maxTokens: 800000, maxCost: 12.5, hardCostLimit: false } }
    expect(api.preflightSkillPlan).toHaveBeenLastCalledWith('1', expected)
    await page.vm.submit(false)
    expect(api.createSkillPlan).toHaveBeenLastCalledWith('1', expected)
    expect(page.container.querySelector('[data-budget-help]').textContent).toContain('不代表模型内部调用次数')
    expect(page.container.querySelector('[data-budget-help]').textContent).toContain('观察到事件后检查并请求终止')
  })

  it('omits disabled Token limits and invalidates preflight when a total budget changes', async () => {
    const page = await mount({ budget: { maxSeconds: 600, maxTokens: 123456 } })
    expect(page.vm.form.limitTokens).toBe(true)
    page.vm.form.limitTokens = false
    await page.vm.checkPlan(); await settle()
    expect(api.preflightSkillPlan.mock.calls[0][1].budget).toEqual({ maxSeconds: 600, maxTurns: 1000, maxToolCalls: 10000 })
    expect(page.vm.canSubmit).toBe(true)
    page.vm.form.maxToolCalls = 5000; await settle()
    expect(page.vm.canSubmit).toBe(false)
    await page.vm.submit(true)
    expect(api.startSkillRun).not.toHaveBeenCalled()
  })

  it('does not execute before preflight, and changing inputs invalidates a successful check', async () => {
    const page = await mount()
    const execute = page.container.querySelector('[data-execute-plan]')
    expect(execute.disabled).toBe(true)
    await page.vm.submit(true)
    expect(api.createSkillPlan).not.toHaveBeenCalled()
    expect(api.startSkillRun).not.toHaveBeenCalled()
    page.container.querySelector('[data-preflight-button]').click(); await settle()
    expect(execute.disabled).toBe(false)
    page.vm.form.repeats = 4; await settle()
    expect(execute.disabled).toBe(true)
    expect(page.container.textContent).toContain('配置已变化，需重新预检')
    await page.vm.submit(true)
    expect(api.startSkillRun).not.toHaveBeenCalled()
  })

  it('keeps a blocked runtime explanation visible and prevents false success', async () => {
    api.preflightSkillPlan.mockResolvedValue({ data: { ready: false, issues: [{ code: 'RUNTIME_UNAVAILABLE', message: '真实运行器尚未接入企业模型' }], estimatedUnits: 6 } })
    const page = await mount()
    page.container.querySelector('[data-preflight-button]').click(); await settle()
    expect(page.container.textContent).toContain('真实运行器尚未接入企业模型')
    expect(page.container.querySelector('[data-execute-plan]').disabled).toBe(true)
    expect(api.createSkillPlan).not.toHaveBeenCalled()
  })

  it('preserves the backend reason and retries an uncertain start with the same plan and idempotency key', async () => {
    api.startSkillRun.mockRejectedValueOnce({ response: { data: { message: '运行请求响应超时', reasonCode: 'GATEWAY_TIMEOUT' } } })
    const page = await mount()
    await page.vm.checkPlan(); await settle()
    page.container.querySelector('[data-execute-plan]').click(); await settle()
    expect(page.container.querySelector('[data-plan-error]').textContent).toContain('GATEWAY_TIMEOUT')
    expect(page.container.textContent).toContain('计划已创建，执行尚未确认')
    const first = api.startSkillRun.mock.calls[0]
    page.container.querySelector('[data-execute-plan]').click(); await settle()
    expect(api.createSkillPlan).toHaveBeenCalledOnce()
    expect(api.startSkillRun).toHaveBeenCalledTimes(2)
    expect(api.startSkillRun.mock.calls[1]).toEqual(first)
  })
})
