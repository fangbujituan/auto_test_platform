export const cloneApiValue = value => value === undefined ? undefined : JSON.parse(JSON.stringify(value))

// Field notes are documentation, independent of values sent over HTTP.
export function apiFieldDescriptions(value = {}) {
  return Object.fromEntries(['params', 'headers', 'body'].map(group => [group,
    Object.fromEntries(Object.entries(value?.[group] || {}).filter(([, note]) => typeof note === 'string' && note !== '')),
  ]))
}

const requestDefaults = {
  method: 'GET', base_url: '', path: '', headers: {}, params: {}, body: {},
  body_type: 'json', prefix_url_id: null, extracts: [], timeout: null,
  assertions: [], pre_script: {}, post_script: {},
}

// Copy every supported HTTP field, including values such as false, 0 and null.
export function apiCaseRequest(value = {}) {
  if (value._executionConfigValid === false) throw new Error('请先修正断言配置中的 JSON 格式错误')
  return Object.fromEntries(Object.entries(requestDefaults).map(([key, fallback]) =>
    [key, cloneApiValue(Object.prototype.hasOwnProperty.call(value, key) ? value[key] : fallback)]))
}

export function apiCaseValueEqual(left, right) {
  if (Object.is(left, right)) return true
  if (left === null || right === null || typeof left !== 'object' || typeof right !== 'object') return false
  if (Array.isArray(left) !== Array.isArray(right)) return false
  const keys = Object.keys(left)
  return keys.length === Object.keys(right).length && keys.every(key =>
    Object.prototype.hasOwnProperty.call(right, key) && apiCaseValueEqual(left[key], right[key]))
}

// Omitted fields retain their saved overrides or continue following the source API.
export function apiCaseRequestChanges(current, snapshot) {
  const baseline = apiCaseRequest(snapshot)
  return Object.fromEntries(Object.entries(apiCaseRequest(current)).filter(([key, value]) =>
    !apiCaseValueEqual(value, baseline[key])))
}

export function rebaseApiCaseAfterSave(current, submitted, result) {
  const snapshot = {
    ...cloneApiValue(submitted),
    ...apiCaseRequest(result.request),
    name: result.name ?? submitted.name,
    description: result.description ?? '',
    field_descriptions: apiFieldDescriptions(result.field_descriptions ?? submitted.field_descriptions),
    status: result.status ?? submitted.status,
  }
  const editable = cloneApiValue(current)
  for (const [key, value] of Object.entries(snapshot)) {
    if (apiCaseValueEqual(current[key], submitted[key])) editable[key] = cloneApiValue(value)
  }
  return { editable, snapshot }
}

export function apiResourceKey(type, id) {
  return `${type || 'api'}_${id}`
}

export function findApiResource(nodes, id, type = 'api') {
  const key = apiResourceKey(type, id)
  for (const node of nodes) {
    if (apiResourceKey(node.type, node.raw_id ?? node.id) === key) return node
    const child = findApiResource(node.children || [], id, type)
    if (child) return child
  }
  return null
}

export function apiCasePayload(tab, name, saveResponse = false) {
  const snapshot = tab.responseData?.responseSnapshot
  return {
    name: name.trim(),
    description: tab.editableApi.description || '',
    field_descriptions: apiFieldDescriptions(tab.editableApi.field_descriptions),
    status: tab.editableApi.status ?? 1,
    request: apiCaseRequest(tab.editableApi),
    save_response: Boolean(saveResponse),
    response: saveResponse && snapshot != null ? cloneApiValue(snapshot) : null,
  }
}
