import request from './request'
import { getEngineCapabilities, getEngineResult, submitManaged, waitForEngineResult, submissionFor } from './apiEngine'
import { activeRunStates, legacyApiResponse } from '../utils/apiEngine'
import { authState } from '../stores/auth'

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

export const getScriptDatabaseConnections = projectId => request({
  url: `/projects/${projectId}/apis/script-database-connections`, method: 'get', silentError: true,
})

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
// 覆盖 legacy 与实际请求快照的同步 POST；managed 提交与单次查询保留全局 10 秒超时。
const LEGACY_API_TEST_TIMEOUT_MS = 330_000

// 测试执行API接口
export async function testApi(projectId, apiId, data, options = {}) {
  return testApiResource(`/projects/${projectId}/apis/${apiId}/test`, data, `api:${projectId}:${apiId}`, options)
}

// Debug a draft without creating an API; each tab owns its submission state.
export function testApiDraft(projectId, data, options = {}) {
  return testApiResource(`/projects/${projectId}/apis/test`, data,
    `api-draft:${projectId}:${options.draftId || 'default'}`, options)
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

export const testApiCase = (projectId, apiId, caseId, data, options = {}) => testApiResource(
  `/projects/${projectId}/apis/${apiId}/cases/${caseId}/test`, data, `api-case:${projectId}:${apiId}:${caseId}`, options
)

async function testApiResource(url, data, scope, options) {
  const capabilities = await getEngineCapabilities()
  if (options.includeRequestSnapshot) {
    return testApiWithRequestSnapshot(url, data, scope, !!capabilities.data?.host?.enabled)
  }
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

async function testApiWithRequestSnapshot(url, data, scope, managed) {
  const pending = managed || hasPendingApiSubmission(scope) ? submissionFor(scope) : null
  if (pending?.run_id) {
    const existing = await getEngineResult(pending.run_id)
    return existingApiResultWithoutSnapshot(existing, pending)
  }
  if (!managed && pending) {
    throw new Error('存在待确认的执行，请先在执行历史确认结果')
  }

  const snapshotData = { ...data, include_request_snapshot: true }
  delete snapshotData.execution_version
  let response
  try {
    response = await request({
      url, method: 'post', data: snapshotData, timeout: LEGACY_API_TEST_TIMEOUT_MS,
      ...(pending ? { headers: { 'Idempotency-Key': pending.idempotency_key } } : {})
    })
  } catch (error) {
    // Only a rejected submission may release its key; failures while querying an accepted run must retain it.
    if ([400, 401, 403, 404, 422, 429].includes(error.response?.status)) pending?.clear()
    throw error
  }

  if (response.data?.run_id && isActiveApiRun(response.data)) {
    pending?.remember(response.data.run_id)
    const result = await existingApiResultWithoutSnapshot(response, pending)
    if (response.data.request_snapshot_available === true && response.data.request_snapshot) {
      result.data.request_snapshot = response.data.request_snapshot
      result.data.request_snapshot_available = true
    }
    return result
  }
  pending?.clear()
  return response
}

function hasPendingApiSubmission(scope) {
  // Read the existing user-scoped entry without creating an idempotency key for legacy execution.
  try {
    return !!JSON.parse(sessionStorage.getItem(`api-engine-submission:${authState.user?.id || 'anonymous'}:${scope}`))?.idempotency_key
  } catch {
    return false
  }
}

function isActiveApiRun(run) {
  return activeRunStates.has(run.state || run.lifecycle)
}

async function existingApiResultWithoutSnapshot(existing, pending) {
  const response = isActiveApiRun(existing.data)
    ? await waitForEngineResult(existing.data.run_id)
    : existing
  pending?.clear()
  return { code: 0, data: { ...legacyApiResponse(response.data),
    request_snapshot: null, request_snapshot_available: false } }
}
