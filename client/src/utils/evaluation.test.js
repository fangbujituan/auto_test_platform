import { describe, expect, it } from 'vitest'
import { canStartEvaluation, evaluationStatus, isActiveEvaluation } from './evaluation'

describe('demo evaluation controls', () => {
  it.each(['pending', 'queued', 'running', 'completed', 'failed', 'cancelled'])(
    '%s demo records remain static and deletable instead of becoming live jobs',
    status => {
      const record = { status, isDemo: true }
      expect(canStartEvaluation(record)).toBe(false)
      expect(isActiveEvaluation(record)).toBe(false)
      expect(evaluationStatus(record)).not.toBe('未知')
    }
  )

  it('preserves real pending execution and active queue behavior, including records without the optional flag', () => {
    expect(canStartEvaluation({ status: 'pending' })).toBe(true)
    expect(isActiveEvaluation({ status: 'pending' })).toBe(false)
    for (const status of ['queued', 'running']) {
      expect(isActiveEvaluation({ status, isDemo: false })).toBe(true)
      expect(canStartEvaluation({ status })).toBe(false)
    }
    expect(evaluationStatus({ status: 'running', cancelRequested: true })).toBe('取消中')
    for (const status of ['completed', 'failed', 'cancelled']) {
      expect(isActiveEvaluation({ status })).toBe(false)
      expect(canStartEvaluation({ status })).toBe(false)
    }
  })

  it('does not activate controls before the record has loaded', () => {
    expect(canStartEvaluation(null)).toBe(false)
    expect(isActiveEvaluation(undefined)).toBe(false)
  })
})
