// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
const api = vi.hoisted(() => ({ validateSkillSuite: vi.fn() }))
vi.mock('../../api/skillEvaluation', () => api)
import ValidatorCheck from './ValidatorCheck.vue'
import { mountComponent, settle } from './testMount'
const pages = []
afterEach(() => { pages.splice(0).forEach(page => page.dispose()); vi.clearAllMocks() })

describe('real validator fixture checks', () => {
  it('submits positive and negative fixtures for the exact revision and displays a failed server verdict', async () => {
    api.validateSkillSuite.mockResolvedValue({ data: { id: 7, revision: 3, validation: { status: 'failed', checks: [{ caseId: 'export', positivePassed: true, negativeRejected: false, passed: false }] } } })
    const page = mountComponent(ValidatorCheck, { projectId: '2', suite: { id: 7, name: '导出验证', revision: 3, cases: [{ id: 'export' }] } }); pages.push(page)
    const fixtures = { export: { positive: { files: { 'output.json': '{}' } }, negative: { files: {} } } }
    page.vm.source = JSON.stringify(fixtures)
    await page.vm.validate(); await settle()
    expect(api.validateSkillSuite).toHaveBeenCalledWith('2', 7, { revision: 3, fixtures })
    expect(page.container.textContent).toContain('验证结果：失败')
    expect(page.container.textContent).toContain('"negativeRejected": false')
  })
  it('rejects invalid fixture JSON without invoking the backend', async () => {
    const page = mountComponent(ValidatorCheck, { projectId: '2', suite: { id: 7, name: '导出验证', revision: 3, cases: [] } }); pages.push(page)
    page.vm.source = '{broken'
    await page.vm.validate(); await settle()
    expect(api.validateSkillSuite).not.toHaveBeenCalled()
    expect(page.container.textContent).toContain('正反样例 JSON 格式错误')
  })
})
