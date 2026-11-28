const SCOPES = ['all', 'participating', 'created', 'recent']
const STATUSES = ['draft', 'pending', 'approved', 'in_progress', 'testing', 'done', 'closed', 'rejected']
const PRIORITIES = ['low', 'medium', 'high', 'critical']
const SORT_FIELDS = ['updated_at', 'created_at', 'priority']
const PAGE_SIZES = [20, 50, 100]
const DEFAULT_COLUMNS = ['status', 'priority', 'assignees', 'sprint', 'tags', 'updated_at']
const COLUMNS = [...DEFAULT_COLUMNS, 'creator_name', 'created_at', 'description', 'owner_name', 'planned_start_date', 'planned_end_date', 'parent_title']
const RECENT_LIMIT = 50
const QUERY_KEYS = [
  'scope', 'keyword', 'statuses', 'priorities', 'sprint_ids', 'assignee_ids', 'tag_ids',
  'owner_ids', 'owner_empty', 'overdue', 'group_by', 'group_key', 'personal', 'advanced_filter', 'layout',
  'sprint_empty', 'assignee_empty', 'sort_by', 'sort_order', 'page', 'per_page',
  'status', 'priority', 'sprint_id', 'assignee_id', 'tag_id', 'creator_id', 'recent_ids',
]

function scalar(value) {
  return Array.isArray(value) ? value[0] : value
}

function text(value) {
  const first = scalar(value)
  return typeof first === 'string' ? first.trim() : ''
}

function positiveInteger(value) {
  const first = scalar(value)
  if (typeof first !== 'number' && typeof first !== 'string') return null
  if (typeof first === 'string' && !/^\d+$/.test(first.trim())) return null
  const number = Number(first)
  return Number.isSafeInteger(number) && number > 0 ? number : null
}

function values(value) {
  return (Array.isArray(value) ? value : [value]).flatMap(item => (
    typeof item === 'string' ? item.split(',').map(part => part.trim()) : [item]
  ))
}

function ids(value, limit = Infinity) {
  return [...new Set(values(value).map(positiveInteger).filter(id => id !== null))].slice(0, limit)
}

function allowedValues(value, allowed) {
  return [...new Set(values(value).filter(item => allowed.includes(item)))]
}

function choice(value, allowed, fallback) {
  const candidate = text(value)
  return allowed.includes(candidate) ? candidate : fallback
}

function flag(value) {
  return [true, 1, '1', 'true'].includes(scalar(value))
}

export function defaultRequirementState() {
  return {
    scope: 'all',
    personal: '',
    advanced_filter: '',
    layout: 'table',
    keyword: '',
    statuses: [],
    priorities: [],
    sprint_ids: [],
    assignee_ids: [],
    tag_ids: [],
    owner_ids: [],
    owner_empty: false,
    overdue: false,
    group_by: 'none',
    group_key: '',
    sprint_empty: false,
    assignee_empty: false,
    sort_by: 'updated_at',
    sort_order: 'desc',
    page: 1,
    per_page: 20,
  }
}

export function parseRequirementId(value) {
  if (Array.isArray(value)) return null
  const id = positiveInteger(value)
  return id !== null && id <= 2_147_483_647 ? id : null
}

export function getRequirementRouteContext(route, expectedName, userId) {
  if (!['RequirementManagement', 'RequirementDetail'].includes(expectedName) || route?.name !== expectedName) return null
  const projectId = parseRequirementId(route.params?.projectId)
  const currentUserId = parseRequirementId(userId)
  const requirementId = expectedName === 'RequirementDetail' ? parseRequirementId(route.params?.reqId) : null
  if (!projectId || !currentUserId || (expectedName === 'RequirementDetail' && !requirementId)) return null
  return { projectId, userId: currentUserId, requirementId }
}

export function safeRequirementListReturn(value, projectId) {
  const project = parseRequirementId(projectId)
  if (!project || typeof value !== 'string' || value.length > 65536 || !value.startsWith('/') || value.startsWith('//') || /[\\\u0000-\u001f]/.test(value)) return null
  try {
    const url = new URL(value, 'https://atp.invalid')
    if (url.origin !== 'https://atp.invalid' || url.pathname !== `/projects/${project}/requirements`) return null
    for (const key of ['detail', 'returnTo', 'recent_ids']) url.searchParams.delete(key)
    url.searchParams.sort()
    return `${url.pathname}${url.search}`
  } catch { return null }
}

function normalizeListAnchor(anchor) {
  if (!anchor || typeof anchor !== 'object') return null
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : 0
  return {
    top: Math.max(0, finite(anchor.top)), left: Math.max(0, finite(anchor.left)),
    offset: finite(anchor.offset), id: parseRequirementId(anchor.id), focusId: parseRequirementId(anchor.focusId),
  }
}

export function saveRequirementListSession(userId, projectId, path, anchor) {
  const key = storageKey(userId, projectId, 'list-session')
  const safePath = safeRequirementListReturn(path, projectId), normalized = normalizeListAnchor(anchor)
  if (!key || !safePath || !normalized) return
  try {
    const stored = JSON.parse(globalThis.sessionStorage.getItem(key) || '[]')
    const entries = Array.isArray(stored) ? stored.filter(entry => entry?.path !== safePath).slice(0, 19) : []
    globalThis.sessionStorage.setItem(key, JSON.stringify([{ path: safePath, anchor: normalized }, ...entries]))
  } catch { /* Session position is optional when browser storage is unavailable. */ }
}

export function getRequirementListSession(userId, projectId, path) {
  const key = storageKey(userId, projectId, 'list-session'), safePath = safeRequirementListReturn(path, projectId)
  if (!key || !safePath) return null
  try {
    const entries = JSON.parse(globalThis.sessionStorage.getItem(key) || '[]')
    return Array.isArray(entries) ? normalizeListAnchor(entries.find(entry => entry?.path === safePath)?.anchor) : null
  } catch { return null }
}

export function parseRequirementQuery(query = {}) {
  const source = query && typeof query === 'object' ? query : {}
  const state = defaultRequirementState()
  state.scope = choice(source.scope, SCOPES, state.scope)
  state.keyword = text(source.keyword)
  state.personal = choice(source.personal, ['followed', 'favorited'], '')
  state.layout = choice(source.layout, ['table', 'board', 'gantt', 'tree'], 'table')
  // Preserve invalid expressions so the server rejects them rather than widening results.
  state.advanced_filter = text(source.advanced_filter)
  state.statuses = allowedValues(source.statuses ?? source.status, STATUSES)
  state.priorities = allowedValues(source.priorities ?? source.priority, PRIORITIES)
  state.sprint_empty = flag(source.sprint_empty)
  state.assignee_empty = flag(source.assignee_empty)
  state.sprint_ids = state.sprint_empty ? [] : ids(source.sprint_ids ?? source.sprint_id)
  state.assignee_ids = state.assignee_empty ? [] : ids(source.assignee_ids ?? source.assignee_id)
  state.tag_ids = ids(source.tag_ids ?? source.tag_id)
  state.owner_empty = flag(source.owner_empty)
  state.owner_ids = state.owner_empty ? [] : ids(source.owner_ids)
  state.overdue = flag(source.overdue)
  state.group_by = choice(source.group_by, ['none', 'status', 'sprint'], 'none')
  const groupKey = text(source.group_key)
  state.group_key = state.group_by === 'status' && STATUSES.includes(groupKey) ? groupKey
    : state.group_by === 'sprint' && (groupKey === 'none' || parseRequirementId(groupKey)) ? groupKey : ''
  if (state.scope !== 'recent') {
    state.sort_by = choice(source.sort_by, SORT_FIELDS, state.sort_by)
    state.sort_order = choice(source.sort_order, ['asc', 'desc'], state.sort_order)
  }
  state.page = positiveInteger(source.page) ?? state.page
  const pageSize = positiveInteger(source.per_page)
  state.per_page = PAGE_SIZES.includes(pageSize) ? pageSize : state.per_page
  return state
}

export function toRequirementQuery(state, baseQuery = {}) {
  const normalized = parseRequirementQuery(state)
  const query = { ...baseQuery }
  QUERY_KEYS.forEach(key => delete query[key])
  if (normalized.scope !== 'all') query.scope = normalized.scope
  if (normalized.keyword) query.keyword = normalized.keyword
  if (normalized.personal) query.personal = normalized.personal
  if (normalized.advanced_filter) query.advanced_filter = normalized.advanced_filter
  if (normalized.layout !== 'table') query.layout = normalized.layout
  for (const key of ['statuses', 'priorities', 'sprint_ids', 'assignee_ids', 'tag_ids', 'owner_ids']) {
    if (normalized[key].length) query[key] = normalized[key].join(',')
  }
  for (const key of ['sprint_empty', 'assignee_empty', 'owner_empty', 'overdue']) {
    if (normalized[key]) query[key] = '1'
  }
  if (normalized.sort_by !== 'updated_at') query.sort_by = normalized.sort_by
  if (normalized.sort_order !== 'desc') query.sort_order = normalized.sort_order
  if (normalized.page !== 1) query.page = String(normalized.page)
  if (normalized.per_page !== 20) query.per_page = String(normalized.per_page)
  if (normalized.group_by !== 'none') query.group_by = normalized.group_by
  if (normalized.group_key) query.group_key = normalized.group_key
  return query
}

export function toRequirementParams(state, projectId, recentIds = []) {
  const normalized = parseRequirementQuery(state)
  const params = {
    // Keep an invalid project explicit so the server rejects it instead of widening the query.
    project_id: positiveInteger(projectId) ?? '',
    scope: normalized.scope,
    sort_by: normalized.sort_by,
    sort_order: normalized.sort_order,
    page: normalized.page,
    per_page: normalized.per_page,
  }
  if (normalized.keyword) params.keyword = normalized.keyword
  if (normalized.personal) params.personal = normalized.personal
  if (normalized.advanced_filter) params.advanced_filter = normalized.advanced_filter
  for (const key of ['statuses', 'priorities', 'sprint_ids', 'assignee_ids', 'tag_ids', 'owner_ids']) {
    if (normalized[key].length) params[key] = normalized[key].join(',')
  }
  for (const key of ['sprint_empty', 'assignee_empty', 'owner_empty', 'overdue']) {
    if (normalized[key]) params[key] = 1
  }
  if (normalized.scope === 'recent') params.recent_ids = ids(recentIds, RECENT_LIMIT).join(',')
  if (normalized.group_by !== 'none') params.group_by = normalized.group_by
  if (normalized.group_key) params.group_key = normalized.group_key
  return params
}

function storageKey(userId, projectId, kind) {
  const user = positiveInteger(userId)
  const project = positiveInteger(projectId)
  return user && project ? `atp:requirements:v1:${user}:${project}:${kind}` : null
}

function readStored(key) {
  if (!key) return null
  try {
    return JSON.parse(globalThis.localStorage.getItem(key))
  } catch {
    return null
  }
}

function writeStored(key, value) {
  if (!key) return
  try {
    globalThis.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Private browsing, blocked storage, and quota limits must not interrupt the workbench.
  }
}

export function getRecentRequirements(userId, projectId) {
  const stored = readStored(storageKey(userId, projectId, 'recent'))
  return Array.isArray(stored) ? ids(stored, RECENT_LIMIT) : []
}

export function recordRecentRequirement(userId, projectId, id) {
  const key = storageKey(userId, projectId, 'recent')
  if (!key) return []
  const previous = getRecentRequirements(userId, projectId)
  const currentId = positiveInteger(id)
  if (currentId === null) return previous
  const recent = [currentId, ...previous.filter(item => item !== currentId)].slice(0, RECENT_LIMIT)
  writeStored(key, recent)
  return recent
}

export function removeRecentRequirement(userId, projectId, id) {
  const key = storageKey(userId, projectId, 'recent')
  if (!key) return []
  const currentId = positiveInteger(id)
  const recent = getRecentRequirements(userId, projectId).filter(item => item !== currentId)
  writeStored(key, recent)
  return recent
}

export function defaultRequirementPreferences() {
  return { columns: [...DEFAULT_COLUMNS], density: 'standard' }
}

function normalizePreferences(preferences) {
  const defaults = defaultRequirementPreferences()
  const source = preferences && typeof preferences === 'object' ? preferences : {}
  return {
    columns: Array.isArray(source.columns) ? allowedValues(source.columns, COLUMNS) : defaults.columns,
    density: choice(source.density, ['standard', 'compact'], defaults.density),
  }
}

export function getRequirementPreferences(userId, projectId) {
  return normalizePreferences(readStored(storageKey(userId, projectId, 'preferences')))
}

export function saveRequirementPreferences(userId, projectId, preferences) {
  const normalized = normalizePreferences(preferences)
  writeStored(storageKey(userId, projectId, 'preferences'), normalized)
  return normalized
}

export function requirementViewConfig(state, preferences) {
  const { page, per_page, group_key, ...query } = parseRequirementQuery(state)
  return { ...query, ...normalizePreferences(preferences) }
}

export function requirementViewSignature(config) {
  const normalized = requirementViewConfig(config, config)
  for (const key of ['statuses', 'priorities', 'sprint_ids', 'assignee_ids', 'tag_ids', 'owner_ids']) normalized[key].sort((a, b) => String(a).localeCompare(String(b)))
  return JSON.stringify(normalized)
}

const DRAFT_LIFETIME = 30 * 24 * 60 * 60 * 1000
export function getRequirementDrafts(userId, projectId, now = Date.now()) {
  const key = storageKey(userId, projectId, 'drafts')
  if (!key) return []
  const stored = JSON.parse(globalThis.localStorage.getItem(key) || '[]')
  if (!Array.isArray(stored)) throw new Error('本地草稿格式无效')
  const entries = stored.filter(item => item && typeof item.id === 'string' && Number.isFinite(item.updated_at) && now - item.updated_at < DRAFT_LIFETIME && item.updated_at <= now && item.form && typeof item.form === 'object').sort((a, b) => b.updated_at - a.updated_at).slice(0, 20)
  if (entries.length !== stored.length) globalThis.localStorage.setItem(key, JSON.stringify(entries))
  return entries
}
export function saveRequirementDraft(userId, projectId, draft, now = Date.now()) {
  const key = storageKey(userId, projectId, 'drafts')
  if (!key) throw new Error('无法确认草稿所属用户或项目')
  const form = Object.fromEntries(['title', 'description', 'status', 'priority', 'sprint_id', 'assignee_ids', 'tag_ids', 'custom_values', 'owner_id', 'planned_start_date', 'planned_end_date'].filter(key => key in draft.form).map(key => [key, draft.form[key]]))
  const saved = JSON.parse(JSON.stringify({id: draft.id || globalThis.crypto?.randomUUID?.() || `draft-${now}-${Math.random().toString(36).slice(2)}`, request_id: draft.request_id, updated_at: now, form}))
  const entries = [saved, ...getRequirementDrafts(userId, projectId, now).filter(item => item.id !== saved.id)].slice(0, 20)
  globalThis.localStorage.setItem(key, JSON.stringify(entries))
  return saved
}
export function deleteRequirementDraft(userId, projectId, id) {
  const key = storageKey(userId, projectId, 'drafts')
  if (!key) throw new Error('无法确认草稿所属用户或项目')
  globalThis.localStorage.setItem(key, JSON.stringify(getRequirementDrafts(userId, projectId).filter(item => item.id !== id)))
}
