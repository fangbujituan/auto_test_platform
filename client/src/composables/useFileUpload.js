import { ref, shallowRef } from 'vue'
import { uploadFile } from '../api/files'
import { validateFile } from '../utils/files'

// Retain an uploaded file across business-operation retries. Invalidation never
// permanently deletes server files; unbound files follow the server expiry policy.
export function useFileUpload(purpose, getProjectId, limits = {}) {
  const file = shallowRef(null)
  const uploadedFile = shallowRef(null)
  const progress = ref(0)
  let revision = 0
  function select(value) {
    revision++
    file.value = value || null
    uploadedFile.value = null
    progress.value = 0
  }
  async function ensureUploaded(signal) {
    if (signal?.aborted) throw new DOMException('操作已取消', 'AbortError')
    validateFile(file.value, typeof limits === 'function' ? limits() : limits)
    if (uploadedFile.value) return uploadedFile.value
    const ticket = revision
    const response = await uploadFile(file.value, {
      purpose, projectId: getProjectId?.(), signal,
      onUploadProgress(event) {
        if (ticket === revision && !signal?.aborted) progress.value = event.total ? Math.min(99, Math.round(event.loaded / event.total * 100)) : 0
      },
    })
    if (ticket !== revision || signal?.aborted) throw new DOMException('操作已取消', 'AbortError')
    if (!response.data?.id) throw new Error('上传响应缺少文件标识，请重试')
    uploadedFile.value = response.data
    progress.value = 100
    return uploadedFile.value
  }
  return { file, uploadedFile, progress, select, ensureUploaded }
}
