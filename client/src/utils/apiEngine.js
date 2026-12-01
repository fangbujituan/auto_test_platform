export const activeRunStates = new Set(['queued', 'pending', 'running', 'cancelling'])

export function runPresentation(run = {}) {
  const state = run.state || run.lifecycle || run.status || 'unknown'
  const active = activeRunStates.has(state)
  const verdict = run.verdict || run.result?.verdict || 'unknown'
  const gate = run.gate || run.result?.gate || 'blocked'
  const report = run.report_status || run.result?.report_status || 'unknown'
  const labels = { queued: '等待中', pending: '等待中', running: '执行中', cancelling: '正在取消',
    cancelled: '已取消', interrupted: '结果未知', timed_out: '已超时', finished: '已结束', completed: '已结束',
    failed: '执行失败', passed: '通过', unverified: '未验证', incomplete: '未完成', error: '执行错误', unknown: '历史结果' }
  const passed = !active && gate === 'passed' && verdict === 'passed' && ['complete', 'degraded'].includes(report)
  const terminalLabel = ['cancelled', 'interrupted', 'timed_out'].includes(state) ? labels[state]
    : report === 'failed' ? '报告失败' : verdict === 'passed' && !passed ? '门禁未通过'
      : labels[verdict] || labels[state] || state
  return { state, verdict, gate, report, active, canCancel: ['queued', 'pending', 'running'].includes(state) && !!run.run_id,
    type: passed ? 'success' : active ? 'primary' : ['failed', 'error'].includes(verdict) ? 'danger' : 'info',
    label: active ? labels[state] : passed ? '验证通过' : terminalLabel,
    verdictLabel: labels[verdict] || verdict }
}

export function formatRate(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : 'N/A'
}

export function legacyApiResponse(run) {
  const result = run.result || {}
  const step = result.steps?.[0] || {}
  return { success: !!step.response, request: step.request, response: step.response,
    error: step.error ? { type: step.error_type, message: step.error } : null,
    duration: step.duration, timestamp: step.started_at, passed: step.status === 'passed',
    scripts: step.scripts || [], assertions: step.assertions || [], extracts: step.extracts || [], run_id: run.run_id,
    lifecycle: result.lifecycle, verdict: result.verdict, report_status: result.report_status,
    gate: result.gate, effective_mode: run.effective_mode }
}

export function persistentSubmission(storage, scope, newKey = () => crypto.randomUUID()) {
  const key = `api-engine-submission:${scope}`
  let saved
  try { saved = JSON.parse(storage.getItem(key)) } catch { saved = null }
  if (!saved?.idempotency_key) {
    saved = { idempotency_key: newKey() }
    storage.setItem(key, JSON.stringify(saved))
  }
  return { ...saved, remember(runId) { storage.setItem(key, JSON.stringify({ ...saved, run_id: runId })) },
    clear() { storage.removeItem(key) } }
}
