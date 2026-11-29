export const statusLabels = {
  draft: '草稿', published: '已发布', queued: '排队中', preparing: '准备中', running: '执行中',
  scoring: '评分中', reviewing: '待复核', cleaning: '清理中', cancelling: '取消中', canceling: '取消中',
  completed: '已结束', finished: '已结束', succeeded: '已结束', cancelled: '已取消', canceled: '已取消',
  passed: '通过', pass: '通过', failed: '失败', fail: '失败', blocked: '已阻断', warning: '需注意',
  inconclusive: '不可判定', unavailable: '不可用', not_ready: '未就绪', not_evaluated: '未判定',
  not_applicable: '不适用',
  pending: '等待', allowed: '允许', rejected: '拒绝', denied: '拒绝', exception_approved: '例外批准',
  timeout: '超时', timed_out: '超时', budget_exhausted: '预算耗尽', infrastructure_error: '执行环境异常',
}
export const labelOf = value => statusLabels[value] || value || '未提供'
export function statusTone(value) {
  if (['passed', 'pass', 'allowed'].includes(value)) return 'success'
  if (['failed', 'fail', 'blocked', 'rejected', 'denied', 'infrastructure_error'].includes(value)) return 'danger'
  if (['inconclusive', 'warning', 'not_ready', 'unavailable', 'exception_approved', 'budget_exhausted', 'timed_out'].includes(value)) return 'warning'
  return 'info'
}
export const isRunActive = run => ['queued', 'preparing', 'running', 'scoring', 'cleaning', 'cancelling', 'canceling'].includes(run?.status)
export const canCancelRun = run => isRunActive(run) && !['cleaning', 'cancelling', 'canceling'].includes(run?.status) && run?.canCancel !== false
export const listData = response => Array.isArray(response?.data) ? response.data : Array.isArray(response?.data?.items) ? response.data.items : []
export const jsonText = value => JSON.stringify(value ?? {}, null, 2)
export function dateText(value) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString('zh-CN', { hour12: false })
}
export function failureText(error, fallback = '操作失败，请重试') {
  const body = error?.response?.data
  const message = body?.message || body?.error || error?.message || fallback
  const details = body?.reasonCode === 'INVALID_REQUEST' && body?.details ? `：${JSON.stringify(body.details)}` : ''
  return body?.reasonCode ? `${message}${details}（${body.reasonCode}）` : message
}
export function defaultCase(index = 1) {
  return { id: `case-${index}`, title: '', type: 'task', prompt: '', severity: 'normal',
    assertions: [{ id: `assert-${index}`, type: 'file_exists', category: 'result', path: 'output.json', expected: true, required: true }] }
}
export function parseCases(source) {
  let parsed
  try { parsed = JSON.parse(source) } catch { throw new Error('用例 JSON 格式错误，请检查逗号、引号和括号') }
  const cases = Array.isArray(parsed) ? parsed : parsed?.cases
  if (!Array.isArray(cases) || !cases.length) throw new Error('至少需要一个用例，JSON 须为用例数组或包含 cases 数组的对象')
  const ids = new Set()
  for (const item of cases) {
    if (!item?.id || !String(item.title || '').trim() || !String(item.prompt || '').trim()) throw new Error('每个用例必须填写 id、标题和用户任务')
    if (ids.has(item.id)) throw new Error(`用例 ID 重复：${item.id}`)
    ids.add(item.id)
    if (!['task', 'routing'].includes(item.type)) throw new Error(`用例 ${item.id} 类型须为 task 或 routing`)
    if (!['critical', 'normal'].includes(item.severity)) throw new Error(`用例 ${item.id} 严重性须为 critical 或 normal`)
    if (item.type === 'routing' && typeof item.expectedTrigger !== 'boolean') throw new Error(`路由用例 ${item.id} 必须设置 expectedTrigger`)
    if (!Array.isArray(item.assertions) || !item.assertions.length) throw new Error(`用例 ${item.id} 至少需要一个断言`)
    if (item.assertions.some(assertion => !assertion.id || !assertion.type || !['result', 'behavior'].includes(assertion.category))) throw new Error(`用例 ${item.id} 的断言须包含 id、type 和 category`)
  }
  return cases
}

// Snapshot equality prevents an old successful preflight from authorizing changed inputs.
export const planFingerprint = payload => JSON.stringify(payload)
export function canExecutePlan(preflight, checkedFingerprint, payload) {
  return preflight?.ready === true && checkedFingerprint === planFingerprint(payload)
}
export function newRequestKey() {
  return globalThis.crypto?.randomUUID?.() || `skill-run-${Date.now()}-${Math.random().toString(36).slice(2)}`
}

export function skillWorkbenchLocation(projectId) {
  const value = typeof projectId === 'number' || typeof projectId === 'string' ? String(projectId) : ''
  return { name: 'SkillEvaluation', ...(/^[1-9]\d*$/.test(value) ? { query: { project_id: value } } : {}) }
}
