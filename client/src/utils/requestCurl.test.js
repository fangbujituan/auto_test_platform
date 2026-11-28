import { describe, expect, it } from 'vitest'
import { buildRequestCurl } from './requestCurl'

const url = 'https://example.test/api/items'
const post = (body, fields = {}) => ({ method: 'POST', url, body_type: 'json', body, body_provided: true, ...fields })

describe('buildRequestCurl execution snapshots', () => {
  it.each([undefined, null, {}, { url: null }, { url: '' }, { url: '   ' }])('omits a command without a URL (%j)', request => {
    expect(buildRequestCurl(request)).toBe('')
  })

  it.each(['/orders', '{{host}}/orders', 'https://{{host}}/orders', 'https://example.test/{{id}}', 'file:///tmp/local', 'https://'])('does not invent a usable target for %s', target => {
    expect(buildRequestCurl({ url: target })).toBe('')
  })

  it('honors explicit prepared metadata before compatibility defaults', () => {
    expect(buildRequestCurl({ url, params: { q: 'pending' }, url_includes_params: false })).toContain(`--url '${url}?q=pending'`)
    expect(buildRequestCurl({ url: `${url}?q=done`, params: { q: 'done' }, url_includes_params: true }, { urlIncludesParams: false }))
      .toContain(`--url '${url}?q=done'`)
  })

  it('uses the prepared URL without adding the retained original params again', () => {
    const preparedUrl = `${url}?q=%E4%B8%AD%E6%96%87+%2B&n=1&n=2`
    const command = buildRequestCurl({ method: 'GET', url: preparedUrl, params: { q: '中文 +', n: [1, 2] }, body_provided: false })
    expect(command).toContain(`--url '${preparedUrl}'`)
    expect(command.match(/n=1/g)).toHaveLength(1)
    expect(command).not.toContain('--data')
  })

  it('does not restore original params after a redirect to a different final URL', () => {
    expect(buildRequestCurl({ method: 'GET', url: `${url}/final`, params: { old: 'query' } })).toContain(`--url '${url}/final'`)
    expect(buildRequestCurl({ method: 'GET', url: `${url}/final`, params: { old: 'query' } })).not.toContain('old=')
  })

  it('preserves a prepared path containing dot segments instead of letting curl normalize it again', () => {
    const command = buildRequestCurl({ method: 'GET', url: 'https://example.test/a/../b', url_includes_params: true })
    expect(command).toContain('--path-as-is')
    expect(command).toContain(`--url 'https://example.test/a/../b'`)
  })

  it('encodes params only for an explicitly unprepared snapshot, preserving duplicate keys and fragments', () => {
    const command = buildRequestCurl({ method: 'GET', url: `${url}?tag=original#section`, params: {
      tag: ['a b', '中文+'], absent: null, mixed: [null, 0, false], symbols: "!'()*~", empty: [],
    } }, { urlIncludesParams: false })
    expect(command).toContain(`--url '${url}?tag=original&tag=a+b&tag=%E4%B8%AD%E6%96%87%2B&mixed=0&mixed=False&symbols=%21%27%28%29%2A~#section'`)
  })

  it.each([`${url}?`, url])('adds an unprepared query to %s', target => {
    expect(buildRequestCurl({ url: target, params: { q: 'x' } }, { urlIncludesParams: false })).toContain(`--url '${url}?q=x'`)
  })

  it.each([[false, 'false'], [0, '0'], [null, 'null'], ['', '""'], [[], '[]'], [{}, '{}']])(
    'preserves an explicitly provided JSON body %j', (body, encoded) => {
      const command = buildRequestCurl(post(body))
      expect(command).toContain(`--header 'Content-Type: application/json'`)
      expect(command).toContain(`--data-raw '${encoded}'`)
    }
  )

  it('respects body_provided=false and infers no body from an unmarked null', () => {
    expect(buildRequestCurl(post({ ignored: true }, { body_provided: false, body_bytes: 'ignored' }))).not.toContain('--data')
    expect(buildRequestCurl({ url, body: null, body_type: 'json' })).not.toContain('--data')
  })

  it('prefers exact visible request bytes over a newly serialized body', () => {
    const command = buildRequestCurl(post({ number: 2 }, {
      body_bytes: '{ "number": 1.00 }\n', headers: { 'content-type': 'application/custom+json', 'CONTENT-LENGTH': '99', 'Transfer-Encoding': 'chunked' },
    }))
    expect(command).toContain(`--data-raw '{ "number": 1.00 }\n'`)
    expect(command).toContain(`--header 'content-type: application/custom+json'`)
    expect(command).not.toMatch(/content-length|transfer-encoding|application\/json/i)
  })

  it('preserves empty wire bytes without replacing them with a nonempty draft body', () => {
    expect(buildRequestCurl(post({ ignored: true }, { body_bytes: '' }))).toContain(`--data-raw ''`)
  })

  it('keeps raw newlines and @ prefixes literal and suppresses curl default content type', () => {
    const command = buildRequestCurl(post('@private-file\r\nsecond line', { body_type: 'raw' }))
    expect(command).toContain(`--data-raw '@private-file\r\nsecond line'`)
    expect(command).toContain(`--header 'Content-Type:'`)
    expect(command).not.toContain('--data-binary')
  })

  it.each(['form', 'form-urlencoded', 'application/x-www-form-urlencoded'])('encodes %s as URL encoded fields, not multipart', body_type => {
    const command = buildRequestCurl(post({ tag: ['a b', 'c+'], active: false, nullable: null, empty: [] }, { body_type }))
    expect(command).toContain(`--header 'Content-Type: application/x-www-form-urlencoded'`)
    expect(command).toContain(`--data-raw 'tag=a+b&tag=c%2B&active=False&nullable=None'`)
    expect(command).not.toContain('--form')
  })

  it('keeps an already encoded form string unchanged', () => {
    expect(buildRequestCurl(post('q=a+b&x=%2F', { body_type: 'form' }))).toContain(`--data-raw 'q=a+b&x=%2F'`)
  })

  it('handles form pairs with duplicate names and an explicit empty form body', () => {
    expect(buildRequestCurl(post([['tag', 'one'], ['tag', 'two']], { body_type: 'form' }))).toContain(`--data-raw 'tag=one&tag=two'`)
    expect(buildRequestCurl(post(null, { body_type: 'form' }))).toContain(`--data-raw ''`)
  })

  it('shell-quotes URL, headers, method and body without evaluating substitutions', () => {
    const command = buildRequestCurl(post("it's $(touch /tmp/never) `id`", {
      method: "POST'$(id)", body_type: 'raw', url: "https://example.test/a'b?x=$(id)",
      headers: { 'X-Trace': "a'b $(id)", 'X-Empty': '' },
    }))
    expect(command).toContain(`--request 'POST'"'"'$(ID)'`)
    expect(command).toContain(`--url 'https://example.test/a'"'"'b?x=$(id)'`)
    expect(command).toContain(`--header 'X-Trace: a'"'"'b $(id)'`)
    expect(command).toContain(`--header 'X-Empty;'`)
    expect(command).toContain(`--data-raw 'it'"'"'s $(touch /tmp/never) \`id\`'`)
  })

  it('keeps redaction placeholders and never substitutes the less authoritative body', () => {
    const command = buildRequestCurl(post({ token: 'draft-must-not-be-used' }, {
      body_bytes: '<redacted>', headers: { Authorization: '<redacted>' },
    }))
    expect(command).toContain(`--header 'Authorization: <redacted>'`)
    expect(command).toContain(`--data-raw '<redacted>'`)
    expect(command).not.toContain('draft-must-not-be-used')
  })

  it('does not invent headers when the entire header object is redacted', () => {
    expect(buildRequestCurl({ url, headers: '<redacted>' })).toBe('')
  })

  it('does not fabricate form data for unsupported unencoded values', () => {
    expect(buildRequestCurl(post(false, { body_type: 'form' }))).toBe('')
    expect(buildRequestCurl(post({ nested: [['a', 'b']] }, { body_type: 'form' }))).toBe('')
  })

  it('pipes binary request bytes through a decoder without treating the wrapper as JSON', () => {
    const command = buildRequestCurl(post({ ignored: true }, { body_type: 'raw', body_bytes: { encoding: 'base64', data: '/wAB' } }))
    expect(command).toMatch(/^printf '%s' '\/wAB' \| base64 -d \|/)
    expect(command).toContain(`--data-binary '@-'`)
    expect(command).not.toContain('ignored')
    expect(command).not.toContain('encoding')
  })

  it('pipes UTF-8 containing NUL without embedding a NUL in a shell argument', () => {
    const command = buildRequestCurl(post('ignored', { body_type: 'raw', body_bytes: '中\0文' }))
    expect(command).toMatch(/^printf '%s' '5LitAOaWhw==' \| base64 -d \|/)
    expect(command).toContain(`--data-binary '@-'`)
    expect(command).not.toContain('\0')
  })

  it('does not invent body bytes for an invalid binary representation', () => {
    expect(buildRequestCurl(post({ ignored: true }, { body_bytes: { encoding: 'base64', data: '<redacted>' } }))).toBe('')
  })

  it('disables URL globbing and uses HEAD response semantics', () => {
    const command = buildRequestCurl({ method: 'HEAD', url: `${url}?a[]=1&x={a,b}`, body_provided: false })
    expect(command).toContain('curl --globoff')
    expect(command).toContain(`--request 'HEAD'`)
    expect(command).toContain('--head')
    expect(command).not.toMatch(/--location|--insecure|--data/)
  })

  it('does not silently discard an unusual HEAD body', () => {
    expect(buildRequestCurl(post('body', { method: 'HEAD', body_type: 'raw' }))).toBe('')
  })

  it('does not mutate the execution snapshot', () => {
    const request = Object.freeze({ ...post(false), headers: Object.freeze({ Accept: 'application/json' }), params: Object.freeze({ q: 'saved' }) })
    const before = JSON.stringify(request)
    expect(buildRequestCurl(request, { urlIncludesParams: false })).toContain('q=saved')
    expect(JSON.stringify(request)).toBe(before)
  })
})
