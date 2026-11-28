export const MISSING_API_REQUEST_TARGET =
  '未发送：请填写基础 URL 或选择已配置前置 URL 的环境'

export function getApiRequestTargetNotice(editableApi, environmentId) {
  // Partial overrides may inherit their target from the saved API on the server.
  if (!editableApi || typeof editableApi !== 'object' ||
      !['path', 'base_url', 'prefix_url_id'].every(key => Object.prototype.hasOwnProperty.call(editableApi, key))) {
    return null
  }
  if (typeof editableApi.path !== 'string' || typeof editableApi.base_url !== 'string') {
    return null
  }

  const path = editableApi.path.trim()
  if (!path || editableApi.base_url.trim() || editableApi.prefix_url_id || environmentId) {
    return null
  }
  // URL schemes and templates need the server's URL validation and resolution.
  if (/^[a-z][a-z\d+.-]*:/i.test(path) || /\{\{[\s\S]*?\}\}/.test(path)) {
    return null
  }
  return MISSING_API_REQUEST_TARGET
}
