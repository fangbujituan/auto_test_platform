import { parseCurl } from './curlParser'
import { normalizeVariableReference, parseVariableJson, stringifyVariableJson } from './apiVariables'

export const AUTOMATION_STEP_GROUPS = [
  { label: '请求步骤', items: [
    { kind: 'api', label: '从接口导入', icon: 'Connection', hint: '复用项目中的接口' },
    { kind: 'case', label: '从单接口用例导入', icon: 'DocumentChecked', hint: '复用请求与校验配置' },
    { kind: 'http', label: 'HTTP 请求', icon: 'Position', hint: '独立配置一个请求' },
    { kind: 'curl', label: '从 cURL 导入', icon: 'Link', hint: '解析为可编辑的 HTTP 请求' }
  ] },
  { label: '逻辑控制', items: [
    { kind: 'group', label: '步骤分组', icon: 'FolderOpened', hint: '组织一组测试步骤' },
    { kind: 'if', label: '条件判断', icon: 'Share', hint: '按条件执行不同分支' },
    { kind: 'foreach', label: '遍历循环', icon: 'Refresh', hint: '逐项遍历数组' },
    { kind: 'for', label: '次数循环', icon: 'RefreshRight', hint: '按指定次数重复执行' }
  ] },
  { label: '其他步骤', items: [
    { kind: 'script', label: '自定义脚本', icon: 'Document', hint: '使用 Python 处理运行变量' },
    { kind: 'database', label: '数据库操作', icon: 'Coin', hint: '使用已配置的数据库连接' },
    { kind: 'wait', label: '等待', icon: 'Timer', hint: '等待指定时间后继续' }
  ] },
  { label: '场景复用', items: [
    { kind: 'scenario-import', label: '导入场景步骤', icon: 'Download', hint: '复制场景步骤并独立维护' },
    { kind: 'scenario', label: '引用场景', icon: 'Link', hint: '运行时执行关联场景' }
  ] }
]
export const AUTOMATION_STEP_LABELS = Object.fromEntries(AUTOMATION_STEP_GROUPS.flatMap(group => group.items.map(item => [item.kind, item.label])))
export const CONDITION_OPERATORS = { eq: '等于', ne: '不等于', gt: '大于', gte: '大于等于', lt: '小于', lte: '小于等于', contains: '包含', exists: '存在', truthy: '为真' }
export const HTTP_METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE', 'CONNECT']
const copy = value => JSON.parse(JSON.stringify(value))
export const formatStepJson = value => stringifyVariableJson(value)
export const defaultScript = () => ({ language: 'python', enabled: true, code: '' })
export const defaultStepRequest = () => ({ name: '', method: 'GET', url: '', headers: {}, params: {}, body: null, body_type: 'json', body_provided: false, timeout: 30, assertions: [], extracts: [], pre_script: {}, post_script: {} })

export function createStepDraft(kind, step) {
  const stepType = kind === 'curl' ? 'http' : (step?.step_type || kind)
  const defaults = {
    http: { request: defaultStepRequest() }, group: {},
    if: { left: '', operator: 'eq', right: '' },
    foreach: { items: [], item_variable: 'item', index_variable: 'index' },
    for: { count: 1, index_variable: 'index' }, wait: { seconds: 1 },
    script: { script: defaultScript() },
    database: { connection_id: null, sql: '', params: {}, output_variable: 'query_result' },
    scenario: { task_id: null }
  }
  const config = { ...copy(defaults[stepType] || {}), ...copy(step?.config || {}) }
  if (stepType === 'http') {
    const source = config.request || {}
    config.request = { ...defaultStepRequest(), ...source, body_provided: source.body_provided ?? (source.body !== undefined && source.body !== null) }
  }
  if (stepType === 'script') config.script = { ...defaultScript(), ...config.script }
  return { step_type: stepType, name: step?.name || step?.ref?.name || AUTOMATION_STEP_LABELS[stepType] || '', config }
}

export function parseStepJson(text, label, type) {
  let value
  try {
    if (typeof text === 'string' && !text.trim()) throw new SyntaxError('Empty JSON')
    value = parseVariableJson(text)
  } catch { throw new Error(`${label}必须是有效 JSON`) }
  if (type === 'object' && (!value || typeof value !== 'object' || Array.isArray(value))) throw new Error(`${label}必须是 JSON 对象`)
  if (type === 'array' && !Array.isArray(value)) throw new Error(`${label}必须是 JSON 数组`)
  return value
}

export function parseForeachItems(text) {
  const value = text.trim()
  const variable = normalizeVariable(value)
  if (variable) return variable
  return parseStepJson(value, '遍历数据', 'array')
}

// The engine resolves complete {{name}} references; canonicalize surrounding
// whitespace in typed controls before submitting their configuration.
function normalizeVariable(value) {
  return normalizeVariableReference(value)
}

export function parseStepNumber(text, label) {
  const value = String(text).trim()
  const variable = normalizeVariable(value)
  if (variable) return variable
  if (!value || !Number.isFinite(Number(value))) throw new Error(`${label}必须是数字或 {{变量}}`)
  return Number(value)
}

export function parseAutomationCurl(text) {
  const parsed = parseCurl(text)
  if (!parsed.url) throw new Error('没有识别到 HTTP / HTTPS 地址，请检查 cURL 命令')
  // 文件引用无法转换为独立的请求内容，避免将 @file 当成实际文件发送。
  if (/(?:-d|--data(?:-binary)?)\s+["']?@|(?:-F|--form)\s+["']?[^\s=]+=@/.test(text)) throw new Error('请先将文件内容填入请求体，再导入 cURL')
  const hasBody = /(?:^|\s)(?:-d|--data(?:-raw|-binary)?|-F|--form)(?:\s|=)/.test(text)
  const formWithoutMethod = /(?:^|\s)(?:-F|--form)\s/.test(text) && !/(?:^|\s)(?:-X|--request)\s/.test(text)
  return {
    ...defaultStepRequest(), name: parsed.name, method: formWithoutMethod ? 'POST' : parsed.method,
    url: parsed.url, headers: parsed.headers,
    // parseCurl 的 URL 已保留完整查询串；再次写入 params 会重复发送参数。
    params: {}, body_type: parsed.body_type,
    body: hasBody ? (parsed.body_type === 'raw' ? parsed.body?.raw ?? '' : parsed.body) : null,
    body_provided: hasBody
  }
}

function variableName(value, label) {
  if (!/^[A-Za-z][A-Za-z0-9_]*$/.test(value || '')) throw new Error(`${label}须以字母开头，仅包含字母、数字、下划线`)
}

export function validateStepDraft(draft, databaseConnections = []) {
  if (!draft.name?.trim()) throw new Error('请输入步骤名称')
  draft = copy(draft)
  const { step_type: kind, config } = draft
  if (kind === 'http') {
    const request = config.request
    if (!request.url?.trim()) throw new Error('请输入请求地址')
    if (!HTTP_METHODS.includes(request.method)) throw new Error('请选择有效的 HTTP 方法')
    if (!(Number.isFinite(request.timeout) && request.timeout > 0)) throw new Error('请求超时必须大于 0 秒')
    if (!['json', 'form', 'raw'].includes(request.body_type)) throw new Error('请选择有效的请求体格式')
    for (const [field, label] of [['headers', '请求头'], ['params', '查询参数']]) {
      if (!request[field] || typeof request[field] !== 'object' || Array.isArray(request[field])) throw new Error(`${label}必须是 JSON 对象`)
    }
    if (!Array.isArray(request.assertions) || !Array.isArray(request.extracts)) throw new Error('断言和提取规则必须是数组')
  } else if (kind === 'if') {
    if (!CONDITION_OPERATORS[config.operator]) throw new Error('请选择条件运算符')
  } else if (kind === 'for') {
    if (!normalizeVariable(config.count) && (!Number.isInteger(config.count) || config.count < 0 || config.count > 1000)) throw new Error('循环次数必须是 0 至 1000 的非负整数或 {{变量}}')
    if (typeof config.count === 'string') config.count = normalizeVariable(config.count)
    variableName(config.index_variable, '循环索引变量')
  } else if (kind === 'foreach') {
    if (!Array.isArray(config.items) && !normalizeVariable(config.items)) throw new Error('遍历数据必须是 JSON 数组或 {{变量}}')
    if (typeof config.items === 'string') config.items = normalizeVariable(config.items)
    variableName(config.item_variable, '当前项变量'); variableName(config.index_variable, '循环索引变量')
    if (config.item_variable === config.index_variable) throw new Error('当前项变量与索引变量不能相同')
  } else if (kind === 'wait') {
    if (!normalizeVariable(config.seconds) && (!Number.isFinite(config.seconds) || config.seconds < 0 || config.seconds > 300)) throw new Error('等待时间必须是 0 至 300 秒的非负数或 {{变量}}')
    if (typeof config.seconds === 'string') config.seconds = normalizeVariable(config.seconds)
  } else if (kind === 'script') {
    if (!config.script?.code?.trim()) throw new Error('请输入 Python 脚本')
  } else if (kind === 'database') {
    if (!databaseConnections.some(connection => String(connection.id) === String(config.connection_id) && connection.enabled !== false)) throw new Error('请选择一个可用的数据库连接')
    if (!config.sql?.trim()) throw new Error('请输入 SQL')
    if (!config.params || typeof config.params !== 'object' || Array.isArray(config.params)) throw new Error('SQL 参数必须是 JSON 对象')
    variableName(config.output_variable, '结果变量')
  } else if (kind === 'scenario') {
    if (!Number.isInteger(config.task_id) || config.task_id < 1) throw new Error('引用场景 ID 必须是正整数')
  } else if (!['group', 'api', 'case'].includes(kind)) throw new Error('不支持的步骤类型')
  return { ...copy(draft), name: draft.name.trim() }
}
