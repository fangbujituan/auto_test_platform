export function formatFileSize(value) {
  if (!Number.isFinite(Number(value)) || value === null) return '—'
  const size = Number(value)
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`
  return `${(size / 1024 / 1024).toFixed(1)} MiB`
}

export function fileError(error, fallback = '文件操作失败') {
  return error?.response?.data?.message || error?.response?.data?.error || error?.message || fallback
}

export function validateFile(file, { maxBytes, extensions } = {}) {
  if (!file) throw new Error('请选择文件')
  const allowed = (extensions || []).map(extension => `.${String(extension).replace(/^\./, '').toLowerCase()}`)
  if (allowed.length && !allowed.some(extension => file.name.toLowerCase().endsWith(extension))) throw new Error(`仅支持 ${allowed.join('、')} 格式`)
  if (maxBytes && file.size > maxBytes) throw new Error(`文件不能超过 ${formatFileSize(maxBytes)}`)
  if (file.size === 0) throw new Error('不能上传空文件')
}

export const isFileCanceled = error => error?.code === 'ERR_CANCELED' || error?.name === 'AbortError'
