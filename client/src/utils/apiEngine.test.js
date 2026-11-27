import { describe, expect, it } from 'vitest'
import { runPresentation, formatRate, legacyApiResponse, persistentSubmission } from './apiEngine'

describe('managed API result presentation', () => {
  it('does not turn a lifecycle completion or absent evidence into green success', () => {
    for (const run of [{ status: 'completed' }, { state: 'finished', verdict: 'unverified', gate: 'blocked' },
      { state: 'finished', verdict: 'passed', gate: 'blocked', report_status: 'failed' },
      { state: 'cancelling', verdict: 'passed', gate: 'passed', report_status: 'complete' }]) {
      expect(runPresentation(run).type).not.toBe('success')
    }
    expect(runPresentation({ state: 'finished', verdict: 'passed', gate: 'passed', report_status: 'complete' }).type).toBe('success')
  })
  it('distinguishes pending cancellation, unverified, and zero denominator', () => {
    expect(runPresentation({ run_id: 'r', state: 'cancelling' }).label).toBe('正在取消')
    expect(runPresentation({ run_id: 'r', state: 'cancelling' }).canCancel).toBe(false)
    expect(formatRate(null)).toBe('N/A')
    expect(formatRate(0)).toBe('0.0%')
  })
  it('preserves status zero and falsy response data', () => {
    const result = legacyApiResponse({ run_id: 'r', result: { steps: [{ status: 'unverified', response: { status_code: 0, body: false } }] } })
    expect(result.response).toEqual({ status_code: 0, body: false })
    expect(result.passed).toBe(false)
  })
  it('retains a submission key after a lost response and remembers the accepted run', () => {
    const entries = new Map()
    const storage = { getItem: key => entries.get(key), setItem: (key, value) => entries.set(key, value), removeItem: key => entries.delete(key) }
    const first = persistentSubmission(storage, 'alice:task:1', () => 'same-key')
    expect(persistentSubmission(storage, 'alice:task:1', () => 'wrong-key').idempotency_key).toBe('same-key')
    first.remember('run-1')
    expect(persistentSubmission(storage, 'alice:task:1').run_id).toBe('run-1')
    expect(persistentSubmission(storage, 'bob:task:1', () => 'different').idempotency_key).toBe('different')
    first.clear()
    expect(persistentSubmission(storage, 'alice:task:1', () => 'new-key').idempotency_key).toBe('new-key')
  })
})
