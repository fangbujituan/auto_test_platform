import request from './request'

// 获取项目列表
export function getProjects() {
  return request({
    url: '/projects',
    method: 'get'
  })
}

export function getProjectSettings(id) {
  return request({ url: `/projects/${id}/settings`, method: 'get', silentError: true })
}

export function getProjectContext(id) {
  return request({ url: `/projects/${id}/context`, method: 'get', silentError: true })
}

export function updateProjectSettings(id, data) {
  return request({ url: `/projects/${id}/settings`, method: 'put', data, silentError: true })
}

// 创建项目
export function createProject(data) {
  return request({
    url: '/projects',
    method: 'post',
    data
  })
}

// 更新项目
export function updateProject(id, data) {
  return request({
    url: `/projects/${id}`,
    method: 'put',
    data
  })
}

// 删除项目
export function deleteProject(id) {
  return request({
    url: `/projects/${id}`,
    method: 'delete'
  })
}
