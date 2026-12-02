import request from './request'

// 获取目录列表（默认 type=api，可传 type=automation 等）
export function getFolders(projectId, params = {}) {
  return request({
    url: `/projects/${projectId}/folders`,
    method: 'get',
    params
  })
}

// 获取目录树（包含接口）
export function getFolderTree(projectId, params = {}) {
  return request({
    url: `/projects/${projectId}/folders/tree`,
    method: 'get',
    params
  })
}

// 获取自动化目录树（包含自动化任务节点）
export function getAutomationFolderTree(projectId) {
  return request({
    url: `/projects/${projectId}/folders/tree`,
    method: 'get',
    params: { type: 'automation' }
  })
}

// 获取Bug目录树（包含Bug）
export function getBugFolderTree(projectId) {
  return request({
    url: `/projects/${projectId}/bugs/tree`,
    method: 'get'
  })
}

// 获取测试用例目录树（包含测试用例）
export function getTestCaseFolderTree(projectId, params = {}) {
  return request({
    url: `/test-cases/tree/${projectId}`,
    params,
    method: 'get'
  })
}

// 初始化项目目录
export function initProjectFolders(projectId) {
  return request({
    url: `/projects/${projectId}/folders/init`,
    method: 'post'
  })
}

// 创建目录（可指定 type，默认 'api'）
export function createFolder(projectId, data) {
  return request({
    url: `/projects/${projectId}/folders`,
    method: 'post',
    data
  })
}

// 更新目录
export function updateFolder(projectId, folderId, data) {
  return request({
    url: `/projects/${projectId}/folders/${folderId}`,
    method: 'put',
    data
  })
}

// 保存同一父目录下的完整目录顺序，由服务端事务写入数据库。
export function reorderFolders(projectId, data) {
  return request({
    url: `/projects/${projectId}/folders/reorder`,
    method: 'put',
    data,
    silentError: true
  })
}

// 根据落点原子保存目录层级、接口归属或同一接口内的用例顺序。
export function moveTreeNode(projectId, data) {
  return request({
    url: `/projects/${projectId}/folders/tree/move`,
    method: 'put',
    data,
    silentError: true
  })
}

// 删除目录
export function deleteFolder(projectId, folderId) {
  return request({
    url: `/projects/${projectId}/folders/${folderId}`,
    method: 'delete'
  })
}
