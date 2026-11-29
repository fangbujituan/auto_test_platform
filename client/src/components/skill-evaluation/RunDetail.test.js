// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
vi.mock('element-plus', () => ({ ElMessageBox: { confirm: vi.fn() } }))
vi.mock('../../api/skillEvaluation', () => ({ cancelSkillRun: vi.fn(), getSkillArtifact: vi.fn(), getSkillQualification: vi.fn(), getSkillReport: vi.fn(), saveSkillBlob: vi.fn(), saveSkillReport: vi.fn() }))
import RunDetail from './RunDetail.vue'
import { mountComponent, settle } from './testMount'
const pages = []
afterEach(() => pages.splice(0).forEach(page => page.dispose()))

describe('runtime usage contract', () => {
  it.each([[12345, '12345 Token'], [0, '0 Token'], [null, 'Token 用量未提供']])('renders server usage.tokens=%s without treating measured zero as unknown', async (tokens, expected) => {
    const page = mountComponent(RunDetail, { projectId: '1', run: { id: 7, status: 'completed', purpose: 'development', gate: { status: 'not_applicable' }, units: [], report: { usage: { tokens, cost: null } } } }); pages.push(page)
    await settle()
    expect(page.container.querySelector('[data-usage-tokens]').textContent).toBe(expected)
    expect(page.container.textContent).toContain('开发试跑不生成发布资格')
    expect(page.container.textContent).toContain('费用未知')
  })
})
