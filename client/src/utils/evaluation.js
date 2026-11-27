export const evaluationTypes = {
  skill: { label: 'Skill', routeName: 'SkillEvaluation' },
  agent: { label: 'Agent', routeName: 'AgentEvaluation' },
  cli: { label: 'CLI', routeName: 'CliEvaluation' }
}

export const statusLabels = {
  pending: '待执行', queued: '排队中', running: '进行中',
  completed: '已完成', failed: '失败', cancelled: '已取消'
}
export const statusTypes = { queued: 'warning', running: 'warning', completed: 'success', failed: 'danger', pending: 'info', cancelled: 'info' }
export const activeStatuses = new Set(['queued', 'running'])
export const checkLabels = { passed: '通过', failed: '未通过', error: '错误', skipped: '已跳过' }

// Demo statuses are snapshots: they never represent a live worker operation.
export function isActiveEvaluation(record) {
  return !!record && !record.isDemo && activeStatuses.has(record.status)
}

export function canStartEvaluation(record) {
  return !!record && !record.isDemo && record.status === 'pending'
}

export function evaluationStatus(record) {
  return record?.cancelRequested && activeStatuses.has(record.status) ? '取消中' : statusLabels[record?.status] || '未知'
}

export function queryText(value) {
  const text = Array.isArray(value) ? value[0] : value
  return typeof text === 'string' ? text.trim() : ''
}

export function positiveInteger(value, fallback) {
  const text = queryText(value)
  if (!/^\d+$/.test(text)) return fallback
  const number = Number(text)
  return Number.isSafeInteger(number) && number > 0 ? number : fallback
}

export function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', { hour12: false })
}

export function displayValue(value) {
  if (value === undefined || value === null || value === '') return '—'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}

export function errorMessage(error, fallback = '请求失败，请重试') {
  return error?.response?.data?.message || error?.response?.data?.error || error?.message || fallback
}
