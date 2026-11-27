import { describe, expect, it } from 'vitest'
import { safeReturnPath, ssoLoginTarget } from './auth'

describe('login return targets', () => {
  it('preserves normal local paths and encoded query parameters', () => {
    expect(safeReturnPath('/projects/4?projectName=API%20tests#cases')).toBe('/projects/4?projectName=API%20tests#cases')
  })

  it.each([
    'https://example.com', '//example.com', '/\\example.com', '/%2fexample.com',
    '/%255cexample.com', '/%25252fexample.com', '/%00path', '/api/auth/logout',
    '/login?redirect=/projects', '/init', '/a/../login', '/a/..//example.com',
    'javascript:alert(1)', ['//example.com'], '/%broken',
  ])('rejects external, malformed and authentication loop targets: %s', value => {
    expect(safeReturnPath(value)).toBe('/dashboard')
  })

  it('starts SSO only through the configured local backend route', () => {
    const config = { mode: 'sso', sso_login_enabled: true, sso_flow: 'redirect', sso_login_url: '/api/auth/sso/login' }
    expect(ssoLoginTarget(config, '/projects/4')).toBe('/api/auth/sso/login?next=%2Fprojects%2F4')
    expect(() => ssoLoginTarget({ ...config, sso_login_url: 'https://example.com' }, '/')).toThrow('登录入口配置无效')
    expect(() => ssoLoginTarget({ ...config, mode: 'local' }, '/')).toThrow()
  })
})
