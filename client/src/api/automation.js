import request from './request'
import { getEngineCapabilities, getEngineRun, submitManaged } from './apiEngine'

// ===== 自动化任务 CRUD =====

/** 获取项目自动化任务列表 */
export function getAutomations(projectId, params) {
  return request({
    url: `/projects/${projectId}/automations`,
    method: 'get',
    params
  })
}

/** 获取自动化任务详情 */
export function getAutomation(projectId, taskId) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}`,
    method: 'get'
  })
}

/** 创建自动化任务 */
export function createAutomation(projectId, data) {
  return request({
    url: `/projects/${projectId}/automations`,
    method: 'post',
    data
  })
}

/** 更新自动化任务 */
export function updateAutomation(projectId, taskId, data) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}`,
    method: 'put',
    data
  })
}

/** 删除自动化任务 */
export function deleteAutomation(projectId, taskId) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}`,
    method: 'delete'
  })
}

// ===== 任务执行 =====

/** 手动触发执行 */
export async function executeAutomation(taskId, data = {}) {
  const capabilities = await getEngineCapabilities()
  if (capabilities.data?.host?.enabled || capabilities.data?.host?.automation_enabled) {
    try {
      return await submitManaged(`/automations/${taskId}/execute`, data, `automation:${taskId}`)
    } catch (error) {
      const problem = error.response?.data?.error
      if (problem?.code !== 'task_already_running' || !problem.details?.run_id) throw error
      // A different tab or trigger won admission. Observe that accepted run.
      return getEngineRun(problem.details.run_id)
    }
  }
  return request({
    url: `/automations/${taskId}/execute`,
    method: 'post',
    data
  })
}

/** 取消执行 */
export function cancelAutomation(taskId, runId) {
  return request({
    url: `/automations/${taskId}/cancel`,
    method: 'post',
    data: { run_id: runId }
  })
}

// ===== 执行历史 =====

/** 获取执行历史列表 */
export function getExecutions(taskId, params) {
  return request({
    url: `/automations/${taskId}/executions`,
    method: 'get',
    params
  })
}

/** 获取执行详情 */
export function getExecutionDetail(execId) {
  return request({
    url: `/executions/${execId}`,
    method: 'get'
  })
}

/** 获取执行统计 */
export function getExecutionStatistics(taskId) {
  return request({
    url: `/automations/${taskId}/statistics`,
    method: 'get'
  })
}

// ===== 关联的接口/用例（cases）管理 =====

/** 获取任务关联的接口/用例列表 */
export function getAutomationCases(projectId, taskId) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}/cases`,
    method: 'get'
  })
}

/**
 * 批量导入接口/用例到任务。
 * @param {{items: {kind:'api'|'case'|'case_mgmt', id:number}[], append?: boolean}} payload
 */
export function importAutomationCases(projectId, taskId, payload) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}/cases`,
    method: 'post',
    data: payload
  })
}

/** 删除单条任务关联记录（不会删除原接口/用例） */
export function deleteAutomationCase(projectId, taskId, caseRowId) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}/cases/${caseRowId}`,
    method: 'delete'
  })
}

/** 批量调整执行顺序：order=[{id, sort_order}] */
export function reorderAutomationCases(projectId, taskId, order) {
  return request({
    url: `/projects/${projectId}/automations/${taskId}/cases/order`,
    method: 'put',
    data: { order }
  })
}

export const getAutomationSources = (projectId, params) => request({
  url: `/projects/${projectId}/automations/sources`, params
})
export const validateAutomation = (projectId, taskId, data = {}) => request({
  url: `/projects/${projectId}/automations/${taskId}/validate`, method: 'post', data
})
export const getActiveAutomationRuns = (projectId, taskId) => request({
  url: `/projects/${projectId}/automations/${taskId}/runs/active`
})
export const updateAutomationStep = (projectId, taskId, stepId, data) => request({
  url: `/projects/${projectId}/automations/${taskId}/cases/${stepId}`, method: 'patch', data
})

export const getAutomationSnapshot = (projectId, taskId, runId) => request({
  url: `/projects/${projectId}/automations/${taskId}/runs/${encodeURIComponent(runId)}/snapshot`
})


/** Create an inline request, control step or scenario reference. */
export const createAutomationStep = (projectId, taskId, data) => request({
  url: `/projects/${projectId}/automations/${taskId}/steps`, method: 'post', data
})
export const importAutomationScenario = (projectId, taskId, data) => request({
  url: `/projects/${projectId}/automations/${taskId}/steps/import-scenario`, method: 'post', data
})
export const getAutomationDatabaseConnections = projectId => request({
  url: `/projects/${projectId}/automations/database-connections`
})
