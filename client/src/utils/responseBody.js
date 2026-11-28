const INDENT = '  '

const isJsonWhitespace = char => char === ' ' || char === '\t' || char === '\n' || char === '\r'

// The input has already been validated. Copy every token verbatim and change
// only whitespace outside strings, retaining number spellings and key order.
function formatJsonPreserveOrder(source) {
  let result = ''
  let depth = 0
  let inString = false
  let escaped = false

  for (let index = 0; index < source.length; index++) {
    const char = source[index]

    if (inString) {
      result += char
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === '"') inString = false
      continue
    }

    if (char === '"') {
      inString = true
      result += char
    } else if (isJsonWhitespace(char)) {
      continue
    } else if (char === '{' || char === '[') {
      result += char
      const closing = char === '{' ? '}' : ']'
      let next = index + 1
      while (isJsonWhitespace(source[next])) next++
      if (source[next] === closing) {
        result += closing
        index = next
      } else {
        depth++
        result += '\n' + INDENT.repeat(depth)
      }
    } else if (char === '}' || char === ']') {
      depth--
      result += '\n' + INDENT.repeat(depth) + char
    } else if (char === ',') {
      result += ',\n' + INDENT.repeat(depth)
    } else if (char === ':') {
      result += ': '
    } else {
      result += char
    }
  }

  return result
}

/** Format response text for both display and copying, without HTML markup. */
export function formatResponseBody(body) {
  if (typeof body !== 'string') {
    if (body === undefined) return ''
    if (typeof body === 'object') return JSON.stringify(body, null, 2) ?? ''
    return String(body)
  }

  try {
    // Validation only: serializing the parsed value would round large numbers,
    // reorder integer keys, discard duplicate keys and rewrite string escapes.
    JSON.parse(body)
  } catch {
    return body
  }
  return formatJsonPreserveOrder(body)
}
