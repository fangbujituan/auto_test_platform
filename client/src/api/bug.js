import request from './request'

const resource = projectId => `/projects/${projectId}/bugs`

export function getBugs(projectId, params = {}, config = {}) {
  return request({ ...config, url: resource(projectId), method: 'get', params })
}
export function getBug(projectId, bugId, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}`, method: 'get' })
}
export function createBug(projectId, data, config = {}) {
  return request({ ...config, url: resource(projectId), method: 'post', data })
}
export function updateBug(projectId, bugId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}`, method: 'put', data })
}
export function deleteBug(projectId, bugId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}`, method: 'delete', params })
}
export function resolveBug(projectId, bugId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/resolve`, method: 'post', data })
}
export function reopenBug(projectId, bugId, data = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/reopen`, method: 'post', data })
}
export function getBugStatistics(projectId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/statistics`, method: 'get', params })
}
// Retained for older callers. The endpoint returns defects without API folders.
export function getBugTree(projectId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/tree`, method: 'get', params })
}
export function getBugWorkbench(projectId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/workbench`, method: 'get', params })
}
export function getBugMetadata(projectId, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/metadata`, method: 'get' })
}
export function updateBugPersonal(projectId, bugId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/personal`, method: 'put', data })
}
export function getBugComments(projectId, bugId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/comments`, method: 'get', params })
}
export function createBugComment(projectId, bugId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/comments`, method: 'post', data })
}
export function getBugActivities(projectId, bugId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/${bugId}/activities`, method: 'get', params })
}
export function getBugViews(projectId, params = {}, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/views`, method: 'get', params })
}
export function createBugView(projectId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/views`, method: 'post', data })
}
export function updateBugView(projectId, viewId, data, config = {}) {
  return request({ ...config, url: `${resource(projectId)}/views/${viewId}`, method: 'put', data })
}
export function deleteBugView(projectId, viewId, revision, config = {}) {
  const params = typeof revision === 'object' ? revision : { revision }
  return request({ ...config, url: `${resource(projectId)}/views/${viewId}`, method: 'delete', params })
}
