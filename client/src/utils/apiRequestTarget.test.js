import { describe, expect, it } from 'vitest'
import { getApiRequestTargetNotice, MISSING_API_REQUEST_TARGET } from './apiRequestTarget'

const relativeApi = { path: '/api/sprints', base_url: '', prefix_url_id: null }

describe('API request target preflight', () => {
  it.each(['/api/sprints', 'api/sprints'])('prompts for a missing target with relative path %s', path => {
    expect(getApiRequestTargetNotice({ ...relativeApi, path }, null)).toBe(
      '未发送：请填写基础 URL 或选择已配置前置 URL 的环境'
    )
  })

  it('treats a whitespace-only base URL as missing', () => {
    expect(getApiRequestTargetNotice({ ...relativeApi, base_url: ' \t ' }, null)).toBe(MISSING_API_REQUEST_TARGET)
  })

  it.each(['https://example.test', '{{host}}'])('allows the server to resolve a configured base URL %s', base_url => {
    expect(getApiRequestTargetNotice({ ...relativeApi, base_url }, null)).toBeNull()
  })

  it('allows an API with a saved prefix even when no environment is selected', () => {
    expect(getApiRequestTargetNotice({ ...relativeApi, prefix_url_id: 7 }, null)).toBeNull()
  })

  it('allows the server to resolve the selected environment', () => {
    expect(getApiRequestTargetNotice(relativeApi, 3)).toBeNull()
  })

  it.each(['http://example.test/api/sprints', 'https://example.test/api/sprints', ' HTTPS://example.test/api/sprints '])(
    'allows an absolute URL path %s', path => {
      expect(getApiRequestTargetNotice({ ...relativeApi, path }, null)).toBeNull()
    }
  )

  it.each(['{{host}}/api/sprints', '/api/{{id}}'])('defers a template path %s to the server', path => {
    expect(getApiRequestTargetNotice({ ...relativeApi, path }, null)).toBeNull()
  })

  it.each([undefined, null, {}, { path: '/api/sprints' }, { path: '/api/sprints', base_url: '' },
    { ...relativeApi, path: null }, { ...relativeApi, base_url: null }])(
    'does not flag incomplete or malformed models (%j)', editableApi => {
      expect(getApiRequestTargetNotice(editableApi, null)).toBeNull()
    }
  )

  it.each(['', '   '])('defers empty path validation (%j) to the server', path => {
    expect(getApiRequestTargetNotice({ ...relativeApi, path }, null)).toBeNull()
  })
})
