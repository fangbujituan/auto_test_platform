import request from './request'

const options = (signal) => ({ signal, silentError: true })

export const getEvaluations = (params, signal) => request.get('/evaluations', { ...options(signal), params })
export const getEvaluation = (id, signal) => request.get(`/evaluations/${encodeURIComponent(id)}`, options(signal))
export const getEvaluationSuites = (type, signal) => request.get('/evaluation-suites', { ...options(signal), params: { type } })
export const getEvaluationAgents = (signal) => request.get('/evaluation-agents', options(signal))
export const createEvaluation = (data) => request.post('/evaluations', data, options())
export const startEvaluation = (id) => request.post(`/evaluations/${encodeURIComponent(id)}/start`, {}, options())
export const cancelEvaluation = (id) => request.post(`/evaluations/${encodeURIComponent(id)}/cancel`, {}, options())
export const deleteEvaluation = (id) => request.delete(`/evaluations/${encodeURIComponent(id)}`, options())

export async function downloadEvaluationArtifact(id, artifact) {
  const path = String(artifact.path).split('/').map(encodeURIComponent).join('/')
  let blob
  try {
    blob = await request.get(`/evaluations/${encodeURIComponent(id)}/artifacts/${path}`, {
      ...options(), responseType: 'blob'
    })
  } catch (error) {
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()) } catch { /* Keep the original download error. */ }
    }
    throw error
  }
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = artifact.name || String(artifact.path).split('/').pop()
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
