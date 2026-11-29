import request from './request'

const root = '/skill-evaluation'
const key = value => encodeURIComponent(String(value))

function options(projectId, signal, extra = {}) {
  if (!projectId) throw new Error('请先选择项目')
  return { silentError: true, signal, ...extra, params: { ...extra.params, project_id: projectId } }
}

export const getSkillOverview = (projectId, signal) => request.get(`${root}/overview`, options(projectId, signal))
export const getSkills = (projectId, signal, params) => request.get(`${root}/skills`, options(projectId, signal, { params }))
export const createSkill = (projectId, data) => request.post(`${root}/skills`, { ...data, projectId }, options(projectId))
export const getSkillVersions = (projectId, id, signal, params) => request.get(`${root}/skills/${key(id)}/versions`, options(projectId, signal, { params }))
export const createSkillVersion = (projectId, id, data, signal) => request.post(`${root}/skills/${key(id)}/versions`, data, options(projectId, signal, { timeout: 120000 }))
export const reviewSkillVersion = (projectId, id, reviewNote) => request.post(`${root}/versions/${key(id)}/review`, { projectId, reviewNote }, options(projectId))
export const getSkillSuites = (projectId, signal, params) => request.get(`${root}/suites`, options(projectId, signal, { params }))
export const createSkillSuite = (projectId, data) => request.post(`${root}/suites`, { ...data, projectId }, options(projectId))
export const updateSkillSuite = (projectId, id, data) => request.put(`${root}/suites/${key(id)}`, data, options(projectId))
export const publishSkillSuite = (projectId, id, data) => request.post(`${root}/suites/${key(id)}/publish`, data, options(projectId))
export const validateSkillSuite = (projectId, id, data) => request.post(`${root}/suites/${key(id)}/validate`, data, options(projectId))
export const getSkillRuntimes = (projectId, signal) => request.get(`${root}/runtimes`, options(projectId, signal))
export const preflightSkillPlan = (projectId, data) => request.post(`${root}/plans/preflight`, { ...data, projectId }, options(projectId, undefined, { timeout: 60000 }))
export const getSkillPlans = (projectId, signal, params) => request.get(`${root}/plans`, options(projectId, signal, { params }))
export const createSkillPlan = (projectId, data) => request.post(`${root}/plans`, { ...data, projectId }, options(projectId, undefined, { timeout: 60000 }))
export const startSkillRun = (projectId, planId, idempotencyKey) => {
  if (!idempotencyKey) throw new Error('缺少执行请求标识，请重新预检')
  return request.post(`${root}/plans/${key(planId)}/runs`, {}, options(projectId, undefined, { headers: { 'Idempotency-Key': idempotencyKey }, timeout: 60000 }))
}
export const getSkillRuns = (projectId, signal, params) => request.get(`${root}/runs`, options(projectId, signal, { params }))
export const getSkillRun = (projectId, id, signal) => request.get(`${root}/runs/${key(id)}`, options(projectId, signal))
export const cancelSkillRun = (projectId, id) => request.post(`${root}/runs/${key(id)}/cancel`, {}, options(projectId))
export const getSkillReport = (projectId, id, signal) => request.get(`${root}/runs/${key(id)}/report`, options(projectId, signal))
export async function getSkillArtifact(projectId, runId, path, signal) {
  const encodedPath = String(path).split('/').map(key).join('/')
  try { return await request.get(`${root}/runs/${key(runId)}/artifacts/${encodedPath}`, options(projectId, signal, { responseType: 'blob' })) }
  catch (error) {
    if (error.response?.data instanceof Blob) { try { error.response.data = JSON.parse(await error.response.data.text()) } catch { /* Keep the original response if it is not JSON. */ } }
    throw error
  }
}
export const getSkillQualification = (projectId, id, signal) => request.get(`${root}/runs/${key(id)}/qualification`, options(projectId, signal))
export const consumeSkillQualification = (projectId, id, data, idempotencyKey) => request.post(`${root}/qualifications/${key(id)}/consume`, data, options(projectId, undefined, { headers: { 'Idempotency-Key': idempotencyKey } }))

export function saveSkillReport(report, runId) {
  const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json;charset=utf-8' })
  saveSkillBlob(blob, `skill-evaluation-${String(runId).replace(/[^a-zA-Z0-9_-]/g, '_')}.json`)
}

export function saveSkillBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
