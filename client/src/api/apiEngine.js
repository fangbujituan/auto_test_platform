import request from './request'
import { persistentSubmission, activeRunStates } from '../utils/apiEngine'
import { authState } from '../stores/auth'

export const getEngineCapabilities = () => request({ url: '/api-engine/capabilities', method: 'get', silentError: true })
export const getEngineRun = runId => request({ url: `/api-engine/runs/${encodeURIComponent(runId)}`, method: 'get' })
export const getEngineResult = runId => request({ url: `/api-engine/runs/${encodeURIComponent(runId)}/result`, method: 'get' })
export const cancelEngineRun = runId => request({ url: `/api-engine/runs/${encodeURIComponent(runId)}/cancel`, method: 'post' })

export function submissionFor(scope) {
  return persistentSubmission(sessionStorage, `${authState.user?.id || 'anonymous'}:${scope}`)
}

export async function submitManaged(url, data, scope) {
  const pending = submissionFor(scope)
  if (pending.run_id) {
    const existing = await getEngineResult(pending.run_id)
    if (activeRunStates.has(existing.data.state)) return existing
    // Display the known terminal result once; a later deliberate click creates a fresh execution.
    pending.clear()
    return existing
  }
  try {
    const response = await request({ url, method: 'post', data: { ...data, execution_version: '2.0' },
      headers: { 'Idempotency-Key': pending.idempotency_key } })
    if (response.data?.run_id) pending.remember(response.data.run_id)
    return response
  } catch (error) {
    // Network/5xx ambiguity retains the original key. A definite rejection permits an edited retry.
    if ([400, 401, 403, 404, 422].includes(error.response?.status)) pending.clear()
    throw error
  }
}

export async function waitForEngineResult(runId, { signal, onUpdate, maxWaitMs = 330000 } = {}) {
  const deadline = Date.now() + maxWaitMs
  while (!signal?.aborted && Date.now() < deadline) {
    const response = await request({ url: `/api-engine/runs/${encodeURIComponent(runId)}/result`, method: 'get', signal })
    onUpdate?.(response.data)
    if (!activeRunStates.has(response.data.state)) return response
    await new Promise(resolve => {
      const done = () => { clearTimeout(timer); signal?.removeEventListener('abort', done); resolve() }
      const timer = setTimeout(done, 700)
      signal?.addEventListener('abort', done, { once: true })
    })
  }
  if (signal?.aborted) return null
  throw new Error('查询等待已结束；运行仍可在执行历史中查询，请勿重复提交')
}
