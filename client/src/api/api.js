import request from './request'
import { getEngineCapabilities, submitManaged, waitForEngineResult, submissionFor } from './apiEngine'
import { legacyApiResponse } from '../utils/apiEngine'

// 获取项目的所有API接口
export function getApis(projectId, params) {
  return request({
    url: `/projects/${projectId}/apis`,
    method: 'get',
    params
  })
}

// 获取单个API接口详情
export function getApi(projectId, apiId) {
  return request({
    url: `/projects/${projectId}/apis/${apiId}`,
    method: 'get'
  })
}

// 创建API接口
export function createApi(projectId, data) {
  return request({
    url: `/projects/${projectId}/apis`,
    method: 'post',
    data
  })
}

// 更新API接口
export function updateApi(projectId, apiId, data) {
  return request({
    url: `/projects/${projectId}/apis/${apiId}`,
    method: 'put',
    data
  })
}

// 删除API接口
export function deleteApi(projectId, apiId) {
  return request({
    url: `/projects/${projectId}/apis/${apiId}`,
    method: 'delete'
  })
}

// 获取API分类列表
export function getApiCategories(projectId) {
  return request({
    url: `/projects/${projectId}/apis/categories`,
    method: 'get'
  })
}

// 旧入口同步等待完整运行：300 秒运行预算 + 30 秒回传余量，兼容已保存的长 timeout。
// 仅覆盖 legacy 测试 POST；managed 提交与单次查询保留全局 10 秒超时。
const LEGACY_API_TEST_TIMEOUT_MS = 330_000

// 测试执行API接口
export async function testApi(projectId, apiId, data) {
  return testApiResource(`/projects/${projectId}/apis/${apiId}/test`, data, `api:${projectId}:${apiId}`)
}

export const getApiCase = (projectId, apiId, caseId) => request({
  url: `/projects/${projectId}/apis/${apiId}/cases/${caseId}`, method: 'get'
})

export const createApiCase = (projectId, apiId, data) => request({
  url: `/projects/${projectId}/apis/${apiId}/cases`, method: 'post', data
})

export const updateApiCase = (projectId, apiId, caseId, data) => request({
  url: `/projects/${projectId}/apis/${apiId}/cases/${caseId}`, method: 'put', data
})

export const deleteApiCase = (projectId, apiId, caseId) => request({
  url: `/projects/${projectId}/apis/${apiId}/cases/${caseId}`, method: 'delete'
})

export const testApiCase = (projectId, apiId, caseId, data) => testApiResource(
  `/projects/${projectId}/apis/${apiId}/cases/${caseId}/test`, data, `api-case:${projectId}:${apiId}:${caseId}`
)

async function testApiResource(url, data, scope) {
  const capabilities = await getEngineCapabilities()
  if (capabilities.data?.host?.enabled) {
    const accepted = await submitManaged(url, data, scope)
    if (accepted.data?.execution_status === 'not_executed') {
      submissionFor(scope).clear()
      return accepted
    }
    const response = await waitForEngineResult(accepted.data.run_id)
    submissionFor(scope).clear()
    return { code: 0, data: legacyApiResponse(response.data) }
  }
  return request({
    url,
    method: 'post',
    data,
    timeout: LEGACY_API_TEST_TIMEOUT_MS
  })
}
