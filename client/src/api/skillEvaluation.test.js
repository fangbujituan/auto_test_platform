import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError } from 'axios'
import request from './request'
import { getSkillArtifact, getSkillReport, getSkills, startSkillRun } from './skillEvaluation'
vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))
const original = request.defaults.adapter
beforeEach(() => vi.clearAllMocks())
afterEach(() => { request.defaults.adapter = original })

describe('project-scoped Skill API', () => {
  it('refuses unscoped reads and missing execution idempotency keys before transport', () => {
    const adapter = vi.fn(); request.defaults.adapter = adapter
    expect(() => getSkills('')).toThrow('请先选择项目')
    expect(() => startSkillRun(1, 2, '')).toThrow('请求标识')
    expect(adapter).not.toHaveBeenCalled()
  })
  it('authenticates report requests and includes the selected project', async () => {
    const adapter = vi.fn(async config => ({ data: { code: 0, data: { gate: { status: 'inconclusive' } } }, config, status: 200, statusText: 'OK', headers: {} }))
    request.defaults.adapter = adapter
    const result = await getSkillReport(2, 7)
    expect(adapter.mock.calls[0][0]).toMatchObject({ url: '/skill-evaluation/runs/7/report', params: { project_id: 2 }, withCredentials: true, silentError: true })
    expect(result.data.gate.status).toBe('inconclusive')
  })
  it('retains structured integrity failures when a binary artifact download returns a JSON error', async () => {
    request.defaults.adapter = config => Promise.reject(new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, {}, { status: 409, data: new Blob([JSON.stringify({ message: '证据摘要校验失败', reasonCode: 'EVIDENCE_INTEGRITY' })], { type: 'application/json' }), config }))
    await expect(getSkillArtifact(2, 7, 'evidence/报告.json')).rejects.toMatchObject({ response: { data: { message: '证据摘要校验失败', reasonCode: 'EVIDENCE_INTEGRITY' } } })
  })
})
