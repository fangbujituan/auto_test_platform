// Names are exact keys: a dot or hyphen does not imply object traversal.
const variableName = '[\\p{L}\\p{N}_.-]+'
const completeReference = new RegExp(`^\\{\\{\\s*(${variableName})\\s*\\}\\}$`, 'u')
const embeddedReference = new RegExp(`\\{\\{\\s*${variableName}\\s*\\}\\}`, 'u')
const referenceAtStart = new RegExp(`^\\{\\{\\s*(${variableName})\\s*\\}\\}`, 'u')

export function normalizeVariableReference(value) {
  const name = typeof value === 'string' ? value.trim().match(completeReference)?.[1] : undefined
  return name ? `{{${name}}}` : undefined
}

export function hasVariableReference(value) {
  return typeof value === 'string' && embeddedReference.test(value)
}

export function variableReferenceRanges(text) {
  if (typeof text !== 'string') return []
  const pattern = new RegExp(`\\{\\{\\s*(${variableName})\\s*\\}\\}`, 'gu')
  return Array.from(text.matchAll(pattern), match => ({
    from: match.index, to: match.index + match[0].length, name: match[1],
  }))
}

// Read a JSON string without interpreting its content as template syntax.
// JSON.parse below remains responsible for validating escapes and delimiters.
function stringEnd(text, start) {
  for (let index = start + 1; index < text.length; index += 1) {
    if (text[index] === '\\') index += 1
    else if (text[index] === '"') return index + 1
  }
  return text.length
}

export function parseVariableJson(text) {
  if (typeof text !== 'string') throw new TypeError('JSON 正文必须是文本')
  if (!text.trim()) return {}
  let json = ''
  for (let index = 0; index < text.length;) {
    if (text[index] === '"') {
      const end = stringEnd(text, index)
      json += text.slice(index, end)
      index = end
      continue
    }
    const reference = text.startsWith('{{', index) ? text.slice(index).match(referenceAtStart)?.[0] : null
    if (reference) {
      const end = index + reference.length
      if (text.slice(end).trimStart().startsWith(':')) {
        throw new SyntaxError('变量引用只能用于 JSON 值，字段名需要双引号')
      }
      // The wire/storage representation stays compatible with the server's
      // typed resolver. Never substitute variable values in JSON source text.
      json += JSON.stringify(reference)
      index = end
    } else {
      json += text[index]
      index += 1
    }
  }
  return JSON.parse(json)
}

export function stringifyVariableJson(value, space = 2) {
  const json = JSON.stringify(value, null, space)
  if (json === undefined) return ''
  let text = ''
  for (let index = 0; index < json.length;) {
    if (json[index] !== '"') {
      text += json[index++]
      continue
    }
    const end = stringEnd(json, index)
    const quoted = json.slice(index, end)
    const content = JSON.parse(quoted)
    const isKey = json.slice(end).trimStart().startsWith(':')
    text += !isKey && completeReference.test(content) ? content : quoted
    index = end
  }
  return text
}

export const JSON_VARIABLE_HINT = '支持直接引用变量，如 {"id": {{user_id}}} 或 {{payload}}；引用值会保留变量原类型。'
