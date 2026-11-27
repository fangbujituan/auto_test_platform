import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AxiosError } from 'axios'
import request, { csrfClient, getCsrfToken, resetCsrfToken } from './request'
import { initializeAuth, login, logout, changePassword, getCurrentUser, updateProfile } from './auth'
import { authState, setUnauthorizedHandler } from '../stores/auth'
import { chatStream } from './ai'

vi.mock('element-plus', () => ({ ElMessage: { error: vi.fn() } }))

const originalAdapter = request.defaults.adapter
const originalCsrfAdapter = csrfClient.defaults.adapter
const localConfig = { mode: 'local', password_login_enabled: true, sso_login_enabled: false }
const response = (config, data) => ({ config, data, status: 200, statusText: 'OK', headers: {} })
const fail = (config, status, error_code = 'FAILED') => new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, {}, {
  data: { code: status, error_code, message: '请求被拒绝' }, config, status, statusText: 'Failed', headers: {},
})

beforeEach(() => {
  vi.clearAllMocks()
  resetCsrfToken()
  Object.assign(authState, { config: null, user: null, initialized: false, loading: false, error: null })
  setUnauthorizedHandler(null)
  vi.stubGlobal('localStorage', { getItem: () => 'forged', removeItem: vi.fn() })
  csrfClient.defaults.adapter = vi.fn(async config => response(config, { code: 0, data: { csrf_token: 'csrf-before-login' } }))
})

afterEach(() => {
  request.defaults.adapter = originalAdapter
  csrfClient.defaults.adapter = originalCsrfAdapter
  setUnauthorizedHandler(null)
  vi.unstubAllGlobals()
})

describe('configurable authentication', () => {
  it('restores identity once from the server and removes legacy browser credentials', async () => {
    const user = { id: 5, username: 'alice' }
    request.defaults.adapter = vi.fn(async config => response(config, {
      code: 0, data: config.url === '/auth/config' ? localConfig : user,
    }))
    const users = await Promise.all([initializeAuth(), initializeAuth()])
    expect(users).toEqual([user, user])
    expect(request.defaults.adapter).toHaveBeenCalledTimes(2)
    expect(authState.user).toEqual(user)
    expect(localStorage.removeItem).toHaveBeenCalledWith('token')
    expect(localStorage.removeItem).toHaveBeenCalledWith('username')
  })

  it('treats current-user 401 as anonymous, without retrying or redirect loops', async () => {
    const redirect = vi.fn()
    setUnauthorizedHandler(redirect)
    request.defaults.adapter = vi.fn(async config => {
      if (config.url === '/auth/config') return response(config, { code: 0, data: localConfig })
      throw fail(config, 401)
    })
    expect(await initializeAuth()).toBeNull()
    expect(authState.initialized).toBe(true)
    expect(redirect).not.toHaveBeenCalled()
    expect(request.defaults.adapter).toHaveBeenCalledTimes(2)
  })

  it('never falls back to password login when config fails or is contradictory', async () => {
    request.defaults.adapter = async config => { throw fail(config, 503) }
    await expect(initializeAuth()).rejects.toMatchObject({ response: { status: 503 } })
    expect(authState.config).toBeNull()
    expect(authState.user).toBeNull()
    request.defaults.adapter = async config => response(config, { code: 0, data: { ...localConfig, mode: 'sso' } })
    await expect(initializeAuth({ force: true })).rejects.toThrow('登录配置无效')
    expect(authState.config).toBeNull()
  })

  it('uses CSRF with cookie login, rotates CSRF after authentication, and clears identity on logout', async () => {
    request.defaults.adapter = vi.fn(async config => response(config, {
      code: 0, data: config.url === '/auth/login' ? { user: { id: 3, username: 'alice' } } : {},
    }))
    await login({ username: 'alice', password: 'test-only' })
    const loginRequest = request.defaults.adapter.mock.calls[0][0]
    expect(loginRequest.withCredentials).toBe(true)
    expect(loginRequest.headers.get('X-CSRF-Token')).toBe('csrf-before-login')
    expect(loginRequest.headers.get('Authorization')).toBeUndefined()
    expect(loginRequest.headers.get('X-Username')).toBeUndefined()
    expect(authState.user.id).toBe(3)
    csrfClient.defaults.adapter = vi.fn(async config => response(config, { code: 0, data: { csrf_token: 'csrf-after-login' } }))
    await logout()
    expect(request.defaults.adapter.mock.calls[1][0].headers.get('X-CSRF-Token')).toBe('csrf-after-login')
    expect(authState.user).toBeNull()
  })

  it('coalesces CSRF bootstrap requests for parallel writes', async () => {
    request.defaults.adapter = vi.fn(async config => response(config, { code: 0 }))
    await Promise.all([request.post('/one', {}), request.put('/two', {})])
    expect(csrfClient.defaults.adapter).toHaveBeenCalledTimes(1)
    expect(request.defaults.adapter).toHaveBeenCalledTimes(2)
  })

  it('clears identity and the old CSRF token after a successful password change', async () => {
    authState.user = { id: 3 }
    request.defaults.adapter = vi.fn(async config => response(config, { code: 0 }))
    await changePassword({ current_password: 'current-test', new_password: 'new-test-only' })
    expect(authState.user).toBeNull()
    expect(authState.initialized).toBe(false)
    csrfClient.defaults.adapter = vi.fn(async config => response(config, { code: 0, data: { csrf_token: 'fresh-login-token' } }))
    expect(await getCsrfToken()).toBe('fresh-login-token')
    expect(request.defaults.adapter).toHaveBeenCalledTimes(1)
  })

  it('updates the shared header identity when current-user data or profile changes', async () => {
    const user = { id: 3, username: 'alice', display_name: 'Alice', email: 'old@example.com', can_change_password: true }
    request.defaults.adapter = vi.fn(async config => response(config, { code: 0, data: user }))
    await getCurrentUser()
    expect(authState.user).toEqual(user)
    const updated = { ...user, email: 'new@example.com' }
    request.defaults.adapter = vi.fn(async config => response(config, { code: 0, data: updated }))
    await updateProfile({ email: updated.email })
    expect(authState.user).toEqual(updated)
  })

  it('fails closed on malformed current-user responses during session restoration', async () => {
    request.defaults.adapter = vi.fn(async config => response(config, {
      code: 0, data: config.url === '/auth/config' ? localConfig : { username: 'unverified' },
    }))
    await expect(initializeAuth()).rejects.toThrow('用户信息响应无效')
    expect(authState.user).toBeNull()
    expect(authState.initialized).toBe(false)
  })

  it('does not use a pre-login CSRF response after the login state has changed', async () => {
    let resolve
    csrfClient.defaults.adapter = config => new Promise(done => { resolve = () => done(response(config, { code: 0, data: { csrf_token: 'stale' } })) })
    const pending = getCsrfToken()
    await vi.waitFor(() => expect(resolve).toBeTypeOf('function'))
    resetCsrfToken()
    resolve()
    await expect(pending).rejects.toThrow('登录状态已变化')
  })

  it.each([401, 403, 503])('never automatically replays a rejected write (%s)', async status => {
    authState.user = { id: 3 }
    const redirect = vi.fn()
    setUnauthorizedHandler(redirect)
    request.defaults.adapter = vi.fn(async config => { throw fail(config, status) })
    await expect(request.post('/execute', {})).rejects.toMatchObject({ response: { status } })
    expect(request.defaults.adapter).toHaveBeenCalledTimes(1)
    expect(redirect).toHaveBeenCalledTimes(status === 401 ? 1 : 0)
    expect(authState.user).toEqual(status === 401 ? null : { id: 3 })
  })

  it('clears an invalid CSRF token for the next deliberate action, without replaying', async () => {
    request.defaults.adapter = vi.fn(async config => { throw fail(config, 403, 'CSRF_INVALID') })
    await expect(request.post('/execute', {})).rejects.toThrow()
    request.defaults.adapter = vi.fn(async config => response(config, { code: 0 }))
    await request.post('/execute', {})
    expect(csrfClient.defaults.adapter).toHaveBeenCalledTimes(2)
    expect(request.defaults.adapter).toHaveBeenCalledTimes(1)
  })
})

describe('SSE authentication', () => {
  it('uses the shared CSRF token and same-origin cookies, without retrying a 401', async () => {
    const redirect = vi.fn()
    setUnauthorizedHandler(redirect)
    const fetchMock = vi.fn(async () => ({ ok: false, status: 401, json: async () => ({ message: '登录已过期' }) }))
    vi.stubGlobal('fetch', fetchMock)
    const onError = vi.fn()
    chatStream({ prompt: 'test' }, vi.fn(), onError, vi.fn())
    await vi.waitFor(() => expect(onError).toHaveBeenCalledOnce())
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      credentials: 'same-origin', headers: { 'X-CSRF-Token': 'csrf-before-login' },
    })
    expect(fetchMock.mock.calls[0][1].headers.Authorization).toBeUndefined()
    expect(redirect).toHaveBeenCalledOnce()
  })

  it('does not submit a stream cancelled while CSRF is being fetched', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const onError = vi.fn()
    const controller = chatStream({}, vi.fn(), onError, vi.fn())
    controller.abort()
    await getCsrfToken()
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(fetchMock).not.toHaveBeenCalled()
    expect(onError).not.toHaveBeenCalled()
  })
})
