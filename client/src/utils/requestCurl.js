const hasOwn = (value, key) => Object.prototype.hasOwnProperty.call(value, key)

function quote(value) {
  const text = String(value)
  if (text.includes('\0')) throw new TypeError('A shell argument cannot contain NUL')
  return `'${text.replace(/'/g, `'"'"'`)}'`
}

function formScalar(value) {
  // requests / urllib encode Python booleans and None this way.
  if (value === null) return 'None'
  if (value === true) return 'True'
  if (value === false) return 'False'
  if (typeof value === 'object') throw new TypeError('Nested form values require encoded request bytes')
  return String(value)
}

function quotePlus(value) {
  return encodeURIComponent(formScalar(value))
    .replace(/[!'()*]/g, character => `%${character.charCodeAt(0).toString(16).toUpperCase()}`)
    .replace(/%20/g, '+')
}

function encodeFields(value, { skipNull = false } = {}) {
  if (value != null && typeof value !== 'object') throw new TypeError('Expected form fields')
  const entries = Array.isArray(value) ? value : Object.entries(value || {})
  const fields = []
  for (const entry of entries) {
    if (!Array.isArray(entry) || entry.length !== 2) throw new TypeError('Expected form field pairs')
    const [name, raw] = entry
    const values = Array.isArray(raw) ? raw
      : raw && typeof raw === 'object' ? Object.keys(raw) : [raw]
    for (const item of values) {
      if (item === undefined || (skipNull && item === null)) continue
      fields.push(`${quotePlus(name)}=${quotePlus(item)}`)
    }
  }
  return fields.join('&')
}

function requestUrl(request, urlIncludesParams) {
  const url = request.url.trim()
  if (urlIncludesParams) return url
  const query = encodeFields(request.params, { skipNull: true })
  if (!query) return url
  const fragmentAt = url.indexOf('#')
  const target = fragmentAt === -1 ? url : url.slice(0, fragmentAt)
  const fragment = fragmentAt === -1 ? '' : url.slice(fragmentAt)
  const queryAt = target.indexOf('?')
  const separator = queryAt === -1 ? '?' : queryAt === target.length - 1 ? '' : '&'
  return target + separator + query + fragment
}

function isBase64(value) {
  return typeof value === 'string' && /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(value)
}

function textBody(text) {
  if (!text.includes('\0')) return { text }
  const bytes = new TextEncoder().encode(text)
  return { base64: btoa(Array.from(bytes, byte => String.fromCharCode(byte)).join('')) }
}

function requestBody(request, bodyType) {
  if (request.body_provided === false) return null
  if (request.body_bytes != null) {
    if (typeof request.body_bytes === 'string') return textBody(request.body_bytes)
    if (request.body_bytes.encoding === 'base64' && isBase64(request.body_bytes.data)) {
      return { base64: request.body_bytes.data }
    }
    throw new TypeError('Unsupported request byte representation')
  }
  if (request.body_provided !== true && (!hasOwn(request, 'body') || request.body == null)) return null
  const body = request.body === undefined ? null : request.body
  if (bodyType === 'form') return textBody(typeof body === 'string' ? body : encodeFields(body))
  if (bodyType === 'raw') return textBody(body == null ? '' : typeof body === 'string' ? body : JSON.stringify(body))
  if (bodyType === 'json') return textBody(JSON.stringify(body))
  throw new TypeError('Cannot reconstruct this body type without request bytes')
}

/**
 * Render the supplied execution snapshot only. Prepared URLs already contain
 * params, including after redirects. Explicit url_includes_params metadata wins;
 * callers can pass urlIncludesParams=false for an older unprepared snapshot.
 * No draft or credential source is consulted, and no generated command is run.
 */
export function buildRequestCurl(request, { urlIncludesParams = true } = {}) {
  if (!request || typeof request.url !== 'string' || !request.url.trim()) return ''
  try {
    const target = request.url.trim()
    if (!/^https?:\/\//i.test(target) || /\{\{[\s\S]*?\}\}/.test(target)) return ''
    // Validate the target without replacing the authoritative URL with a
    // normalized URL string (which could alter its prepared path/query).
    new URL(target)
    const method = String(request.method || 'GET').trim().toUpperCase() || 'GET'
    const rawType = String(request.body_type || 'json').toLowerCase()
    const bodyType = ['form', 'form-urlencoded', 'x-www-form-urlencoded', 'application/x-www-form-urlencoded'].includes(rawType)
      ? 'form' : rawType
    const body = requestBody(request, bodyType)
    // curl's --head avoids waiting for a HEAD response body, but conflicts
    // with its data/upload modes. Do not silently discard an unusual HEAD body.
    if (method === 'HEAD' && body) return ''

    // A prepared URL can contain literal dot segments after percent decoding.
    // curl must not normalize that captured path a second time.
    const parts = ['curl --globoff --path-as-is', `--request ${quote(method)}`]
    if (method === 'HEAD') parts.push('--head')
    const includesParams = typeof request.url_includes_params === 'boolean'
      ? request.url_includes_params : urlIncludesParams
    parts.push(`--url ${quote(requestUrl(request, includesParams))}`)
    const headers = new Map()
    if (request.headers != null && (typeof request.headers !== 'object' || Array.isArray(request.headers))) return ''
    for (const [name, value] of Object.entries(request.headers || {})) {
      if (!name || value == null) continue
      const normalized = name.toLowerCase()
      // The visible body can have been redacted. Its original byte length and
      // transfer framing must not override curl's length for this replay.
      if (normalized === 'content-length' || normalized === 'transfer-encoding') continue
      headers.set(normalized, [name, String(value)])
    }
    if (body && !headers.has('content-type')) {
      if (bodyType === 'json') headers.set('content-type', ['Content-Type', 'application/json'])
      if (bodyType === 'form') headers.set('content-type', ['Content-Type', 'application/x-www-form-urlencoded'])
    }
    for (const [name, value] of headers.values()) {
      // curl uses a semicolon to send an explicitly empty header value.
      parts.push(`--header ${quote(value === '' ? `${name};` : `${name}: ${value}`)}`)
    }
    if (body && !headers.has('content-type')) parts.push(`--header 'Content-Type:'`)
    if (body?.base64 !== undefined) {
      parts.push(`--data-binary '@-'`)
      return `printf '%s' ${quote(body.base64)} | base64 -d | \\\n${parts.join(' \\\n  ')}`
    }
    // --data-raw preserves literal @ prefixes instead of reading local files.
    if (body) parts.push(`--data-raw ${quote(body.text)}`)
    return parts.join(' \\\n  ')
  } catch {
    // Invalid/unrepresentable evidence must not turn the response panel into an
    // error or generate a command that silently changes the request body.
    return ''
  }
}
