export const BUG_SCOPES = [
  { value: 'all', label: '全部缺陷' }, { value: 'recent', label: '最近浏览' },
  { value: 'created', label: '我创建的' }, { value: 'participated', label: '我参与的' },
  { value: 'followed', label: '我关注的' }, { value: 'favorited', label: '我收藏的' },
]
export const BUG_LAYOUTS = [
  { value: 'table', label: '表格' }, { value: 'board', label: '看板' },
  { value: 'gantt', label: '排期' }, { value: 'tree', label: '关联树' }, { value: 'metrics', label: '度量' },
]
export const BUG_COLUMNS = [
  { value: 'status', label: '状态', width: 112 }, { value: 'priority', label: '优先级', width: 96 },
  { value: 'current_owner_name', label: '当前负责人', width: 126 },
  { value: 'category', label: '业务分类', width: 126 }, { value: 'module', label: '所属模块', width: 120 },
  { value: 'issue_type', label: '问题类型', width: 120 }, { value: 'environment', label: '发生环境', width: 120 },
  { value: 'reporter_name', label: '报告人', width: 110 }, { value: 'assignee_name', label: '经办人', width: 110 },
  { value: 'planned_end_date', label: '计划完成', width: 126 }, { value: 'updated_at', label: '更新时间', width: 166 },
]
export const DEFAULT_BUG_COLUMNS = ['status', 'priority', 'current_owner_name', 'category', 'issue_type', 'updated_at']
const queryFields = ['keyword', 'status', 'priority', 'severity', 'category', 'module', 'environment',
  'issue_type', 'assignee_id', 'reporter_id', 'verifier_id', 'requirement_id']
export function positiveId(value) {
  return /^\d+$/.test(String(value || '')) && Number.isSafeInteger(Number(value)) && Number(value) > 0 ? Number(value) : null
}
export function defaultBugQuery() {
  return { scope: 'all', keyword: '', status: '', priority: '', severity: '', category: '', module: '',
    environment: '', issue_type: '', assignee_id: '', reporter_id: '', verifier_id: '', requirement_id: '',
    include_terminated: false, sort_by: 'updated_at', sort_order: 'desc', group_by: '', group_key: '',
    layout: 'table', density: 'standard', columns: [...DEFAULT_BUG_COLUMNS], advanced_filter: null,
    page: 1, per_page: 20 }
}
export function parseBugQuery(query = {}) {
  const state = defaultBugQuery()
  for (const field of queryFields) state[field] = typeof query[field] === 'string' ? query[field].slice(0, 500) : ''
  for (const field of queryFields) if (query[field] != null && typeof query[field] === 'object') state.filter_error = '链接中的筛选参数重复或格式无效，请清空筛选后重试。'
  for (const field of ['assignee_id', 'reporter_id', 'verifier_id', 'requirement_id']) {
    const value = query[field]
    state[field] = positiveId(value) || ''
    if (value != null && value !== '' && (Array.isArray(value) || !positiveId(value))) state.filter_error = '链接中的人员或关联需求编号无效，请清空筛选后重试。'
  }
  if (BUG_SCOPES.some(o => o.value === query.scope)) state.scope = query.scope
  if (BUG_LAYOUTS.some(o => o.value === query.layout)) state.layout = query.layout
  if (['created_at', 'updated_at', 'priority', 'status', 'title', 'planned_end_date'].includes(query.sort_by)) state.sort_by = query.sort_by
  if (query.sort_order === 'asc') state.sort_order = 'asc'
  if (['status', 'priority', 'category', 'assignee_id', 'environment', 'module'].includes(query.group_by)) state.group_by = query.group_by
  if (state.group_by && typeof query.group_key === 'string') state.group_key = query.group_key
  state.include_terminated = ['true', '1', true].includes(query.include_terminated)
  state.page = positiveId(query.page) || 1
  state.per_page = [20, 50, 100].includes(Number(query.per_page)) ? Number(query.per_page) : 20
  if (['compact', 'standard', 'comfortable'].includes(query.density)) state.density = query.density
  if (typeof query.columns === 'string') state.columns = [...new Set(query.columns.split(','))].filter(c => BUG_COLUMNS.some(o => o.value === c))
  if (query.advanced_filter) {
    try {
      const filter = typeof query.advanced_filter === 'string' ? JSON.parse(query.advanced_filter) : JSON.parse(JSON.stringify(query.advanced_filter))
      if (!filter || typeof filter !== 'object' || Array.isArray(filter)) throw new Error('Invalid filter')
      if (Array.isArray(filter.conditions)) state.advanced_filter = filter
      else if (typeof filter.field === 'string') state.advanced_filter = { logic: 'and', conditions: [filter] }
      else throw new Error('Invalid filter')
    }
    catch { state.filter_error = '链接中的高级筛选无效，请清空筛选后重试。' }
  }
  return state
}
export function toBugQuery(state) {
  const defaults = defaultBugQuery(), query = {}
  for (const field of Object.keys(defaults)) {
    const value = state[field]
    if (value == null || value === '' || JSON.stringify(value) === JSON.stringify(defaults[field])) continue
    query[field] = field === 'advanced_filter' ? JSON.stringify(value) : field === 'columns' ? value.join(',') : String(value)
  }
  return query
}
export function bugApiParams(state) {
  const params = { page: state.page, per_page: state.per_page, scope: state.scope, sort_by: state.sort_by,
    sort_order: state.sort_order, include_terminated: state.include_terminated ? '1' : '0' }
  if (state.scope === 'recent') { delete params.sort_by; delete params.sort_order }
  for (const field of [...queryFields, 'group_by', 'group_key']) if (state[field] !== '' && state[field] != null) params[field] = state[field]
  if (state.advanced_filter) params.advanced_filter = JSON.stringify(state.advanced_filter)
  return params
}
export function bugViewConfig(state) {
  const { page, per_page, group_key, filter_error, ...config } = state
  return JSON.parse(JSON.stringify(config))
}
export function bugStateFromView(config) {
  return parseBugQuery({ ...config, columns: Array.isArray(config.columns) ? config.columns.join(',') : undefined })
}
export const newBugRequestId = () => globalThis.crypto?.randomUUID?.() || `bug-${Date.now()}-${Math.random().toString(36).slice(2)}`
export function newBugForm() {
  return { title: '', description: '', priority: 'medium', severity: 'normal', category: '', module: '',
    environment: '', version: '', assignee_id: null, verifier_id: null, terminal_type: '', issue_type: '',
    discovery_stage: '', discovery_method: '', steps_to_reproduce: '', expected_result: '', actual_result: '',
    planned_start_date: null, planned_end_date: null, related_requirement_ids: [], tags: [] }
}
const draftKey = (user, project) => {
  if (!positiveId(user) || !positiveId(project)) throw new Error('登录或项目上下文无效')
  return `bug-workbench:drafts:${user}:${project}`
}
export function getBugDrafts(user, project) {
  const drafts = JSON.parse(localStorage.getItem(draftKey(user, project)) || '[]')
  if (!Array.isArray(drafts) || drafts.some(d => !d?.id || !d.form || typeof d.form !== 'object')) throw new Error('本地草稿格式无效')
  return drafts
}
export function saveBugDraft(user, project, draft) {
  const drafts = getBugDrafts(user, project), saved = { ...draft, id: draft.id || newBugRequestId(), updated_at: new Date().toISOString() }
  const next = [saved, ...drafts.filter(d => d.id !== saved.id)]
  if (next.length > 30) throw new Error('草稿箱已满，请先清理已完成的草稿')
  localStorage.setItem(draftKey(user, project), JSON.stringify(next))
  return saved
}
export function deleteBugDraft(user, project, id) {
  localStorage.setItem(draftKey(user, project), JSON.stringify(getBugDrafts(user, project).filter(d => d.id !== id)))
}
export function bugStatusType(status) {
  return ({ resolved: 'success', closed: 'success', invalid: 'info', terminated: 'info', on_hold: 'warning', deferred: 'warning', reopened: 'danger' })[status] || 'primary'
}
