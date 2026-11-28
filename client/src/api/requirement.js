import request from './request'

// ==================== 需求接口 ====================

export function getRequirements(params, config = {}) {
  return request({ ...config, url: '/requirements', method: 'get', params })
}

export function getRequirement(id, config = {}) {
  return request({ ...config, url: `/requirements/${id}`, method: 'get' })
}

export function createRequirement(data, config = {}) {
  return request({ ...config, url: '/requirements', method: 'post', data })
}

export function updateRequirement(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}`, method: 'put', data })
}

export function getRequirementOverview(params, config = {}) {
  return request({ ...config, url: '/requirements/overview', method: 'get', params })
}

export function getRequirementMetadata(params, config = {}) {
  return request({ ...config, url: '/requirements/metadata', method: 'get', params })
}

export function getRequirementNeighbors(id, params, config = {}) {
  return request({ ...config, url: `/requirements/${id}/neighbors`, method: 'get', params })
}

export function deleteRequirement(id, config = {}) {
  return request({ ...config, url: `/requirements/${id}`, method: 'delete' })
}

export function getRequirementStatuses() {
  return request({ url: '/requirements/statuses', method: 'get' })
}

export function getRequirementViews(params, config = {}) {
  return request({ ...config, url: '/requirements/views', method: 'get', params })
}
export function createRequirementView(data, config = {}) {
  return request({ ...config, url: '/requirements/views', method: 'post', data })
}
export function updateRequirementView(id, data, config = {}) {
  return request({ ...config, url: `/requirements/views/${id}`, method: 'put', data })
}
export function deleteRequirementView(id, data, config = {}) {
  return request({ ...config, url: `/requirements/views/${id}`, method: 'delete', data })
}
export function getRequirementGroups(params, config = {}) {
  return request({ ...config, url: '/requirements/groups', method: 'get', params })
}
export function batchUpdateRequirements(data, config = {}) {
  return request({ ...config, url: '/requirements/batch', method: 'post', data })
}
export function getRequirementComments(id, params, config = {}) {
  return request({ ...config, url: `/requirements/${id}/comments`, method: 'get', params })
}
export function createRequirementComment(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}/comments`, method: 'post', data })
}
export function getRequirementActivities(id, params, config = {}) {
  return request({ ...config, url: `/requirements/${id}/activities`, method: 'get', params })
}
export function getRequirementSettings(params, config = {}) {
  return request({ ...config, url: '/requirements/extension-settings', method: 'get', params })
}
export function updateRequirementSettings(data, config = {}) {
  return request({ ...config, url: '/requirements/extension-settings', method: 'put', data })
}
export function getRequirementExtensions(id, config = {}) {
  return request({ ...config, url: `/requirements/${id}/extensions`, method: 'get' })
}
export function updateRequirementExtensions(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}/extensions`, method: 'put', data })
}
export function updateRequirementPersonal(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}/personal`, method: 'put', data })
}
export function getRequirementTracking(id, params, config = {}) {
  return request({ ...config, url: `/requirements/${id}/tracking`, method: 'get', params })
}
export function getRequirementTrackingCandidates(id, params, config = {}) {
  return request({ ...config, url: `/requirements/${id}/tracking/candidates`, method: 'get', params })
}
export function addRequirementRelations(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}/relations`, method: 'post', data })
}
export function removeRequirementRelations(id, data, config = {}) {
  return request({ ...config, url: `/requirements/${id}/relations`, method: 'delete', data })
}
export function getLinkedApiCase(id, config = {}) {
  return request({ ...config, url: `/cases/${id}`, method: 'get' })
}
export function getRequirementExecutionResult(path, config = {}) {
  if (typeof path !== 'string' || !/^\/api\/(?:api-engine\/runs\/[a-zA-Z0-9-]+\/result|results\/[1-9]\d*)$/.test(path)) {
    return Promise.reject(new Error('执行结果地址无效'))
  }
  return request({ ...config, url: path.slice(4), method: 'get' })
}

// ==================== 冲刺接口 ====================

export function getSprints(params) {
  return request({ url: '/sprints', method: 'get', params })
}

export function getSprint(id) {
  return request({ url: `/sprints/${id}`, method: 'get' })
}

export function createSprint(data) {
  return request({ url: '/sprints', method: 'post', data })
}

export function updateSprint(id, data) {
  return request({ url: `/sprints/${id}`, method: 'put', data })
}

export function deleteSprint(id) {
  return request({ url: `/sprints/${id}`, method: 'delete' })
}

// ==================== 标签接口 ====================

export function getTags() {
  return request({ url: '/tags', method: 'get' })
}

export function createTag(data) {
  return request({ url: '/tags', method: 'post', data })
}

export function updateTag(id, data, config = {}) {
  return request({ ...config, url: `/tags/${id}`, method: 'put', data })
}

export function deleteTag(id) {
  return request({ url: `/tags/${id}`, method: 'delete' })
}

// ==================== 操作日志接口 ====================

export function getOperationLogs(params) {
  return request({ url: '/operation-logs', method: 'get', params })
}
