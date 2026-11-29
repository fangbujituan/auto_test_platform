import { describe, expect, it } from 'vitest'
import { canExecutePlan, defaultCase, parseCases, planFingerprint, skillWorkbenchLocation } from './skillEvaluation'

describe('Skill case import', () => {
  const valid = () => ({ ...defaultCase(), title: '导出结果', prompt: '导出文档到 output.json' })
  it('preserves additional execution fields when importing an edited suite', () => {
    const item = { ...valid(), turns: ['补充页码'], tags: ['边界'], timeoutSeconds: 120 }
    expect(parseCases(JSON.stringify({ cases: [item] }))).toEqual([item])
  })
  it('rejects duplicate identities and routing cases without an expected decision', () => {
    expect(() => parseCases(JSON.stringify([valid(), valid()]))).toThrow('ID 重复')
    expect(() => parseCases(JSON.stringify([{ ...valid(), type: 'routing' }]))).toThrow('expectedTrigger')
  })
  it('never reuses a successful preflight for changed budget or project inputs', () => {
    const data = { projectId: 1, budget: { maxSeconds: 600 } }
    expect(canExecutePlan({ ready: true }, planFingerprint(data), data)).toBe(true)
    expect(canExecutePlan({ ready: true }, planFingerprint(data), { ...data, projectId: 2 })).toBe(false)
    expect(canExecutePlan({ ready: true }, planFingerprint(data), { ...data, budget: { maxSeconds: 900 } })).toBe(false)
  })
  it('preserves a selected project when navigating and otherwise opens the project selector', () => {
    expect(skillWorkbenchLocation(12)).toEqual({ name: 'SkillEvaluation', query: { project_id: '12' } })
    expect(skillWorkbenchLocation('12')).toEqual({ name: 'SkillEvaluation', query: { project_id: '12' } })
    expect(skillWorkbenchLocation(undefined)).toEqual({ name: 'SkillEvaluation' })
    expect(skillWorkbenchLocation(['12', '13'])).toEqual({ name: 'SkillEvaluation' })
  })
})
