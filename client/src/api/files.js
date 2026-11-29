import request from './request'

const key = value => encodeURIComponent(String(value))
const options = (signal, extra = {}) => ({ silentError: true, signal, ...extra })
const scope = projectId => projectId ? { project_id: projectId } : {}

export const getFilePolicy = (projectId, signal) => request.get('/files/policy', options(signal, { params: scope(projectId) }))
export const getFiles = (projectId, params = {}, signal) => request.get('/files', options(signal, { params: { ...params, ...scope(projectId) } }))
export const getFile = (id, signal) => request.get(`/files/${key(id)}`, options(signal))
export function uploadFile(file, { purpose = 'attachment', projectId, signal, onUploadProgress } = {}) {
  const body = new FormData()
  body.append('file', file)
  body.append('purpose', purpose)
  if (projectId) body.append('projectId', String(projectId))
  return request.post('/files', body, options(signal, { onUploadProgress, timeout: 120000 }))
}
export const trashFile = (id, signal) => request.delete(`/files/${key(id)}`, options(signal))
export const restoreFile = (id, signal) => request.post(`/files/${key(id)}/restore`, {}, options(signal))
export async function downloadFile(id, signal) {
  try { return await request.get(`/files/${key(id)}/download`, options(signal, { responseType: 'blob', timeout: 120000 })) }
  catch (error) {
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()) } catch { /* Keep non-JSON download errors intact. */ }
    }
    throw error
  }
}

export function saveFileBlob(blob, name) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = String(name || 'download').replace(/[\\/\u0000-\u001f]/g, '_')
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
