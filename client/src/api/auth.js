import request, { resetCsrfToken } from './request'
import { authState, clearIdentity, removeLegacyCredentials } from '../stores/auth'

let initialization = null

export async function loadAuthConfig() {
  const res = await request.get('/auth/config', { silentError: true, skipAuthRedirect: true })
  const config = res.data
  if (!['local', 'sso'].includes(config?.mode)) throw new Error('登录配置无效，请联系管理员')
  if (config.mode === 'local' && (config.password_login_enabled !== true || config.sso_login_enabled !== false)) throw new Error('登录配置无效，请联系管理员')
  if (config.mode === 'sso' && (config.sso_login_enabled !== true || config.password_login_enabled !== false)) throw new Error('登录配置无效，请联系管理员')
  authState.config = config
  return config
}

export async function initializeAuth({ force = false } = {}) {
  if (initialization) return initialization
  if (authState.initialized && !force) return authState.user
  removeLegacyCredentials()
  authState.loading = true
  authState.error = null
  if (force) authState.config = null
  initialization = (async () => {
    try {
      await loadAuthConfig()
      try {
        const result = await getCurrentUser({ silentError: true, skipAuthRedirect: true })
        authState.user = result.data
      } catch (error) {
        if (error.response?.status !== 401) throw error
        authState.user = null
      }
      authState.initialized = true
      return authState.user
    } catch (error) {
      authState.user = null
      authState.initialized = false
      authState.error = error.response?.data?.message || error.message || '无法连接登录服务'
      throw error
    } finally {
      authState.loading = false
      initialization = null
    }
  })()
  return initialization
}

export async function login(data) {
  const res = await request({
    url: '/auth/login',
    method: 'post',
    data,
    silentError: true,
    skipAuthRedirect: true,
  })
  resetCsrfToken()
  if (!res.data?.user?.id) throw new Error('登录响应无效，请重试')
  authState.user = res.data.user
  authState.initialized = true
  removeLegacyCredentials()
  return res
}

export async function logout() {
  const res = await request({
    url: '/auth/logout',
    method: 'post'
  })
  resetCsrfToken()
  clearIdentity()
  return res
}

export async function getCurrentUser(options = {}) {
  const res = await request({
    url: '/auth/current',
    method: 'get',
    ...options,
  })
  if (!res.data?.id) throw new Error('用户信息响应无效，请刷新后重试')
  authState.user = res.data
  return res
}

export async function updateProfile(data) {
  const res = await request({
    url: '/auth/profile',
    method: 'put',
    data
  })
  if (res.data?.id) authState.user = res.data
  return res
}

export async function changePassword(data) {
  const res = await request({
    url: '/auth/password',
    method: 'put',
    data
  })
  resetCsrfToken()
  clearIdentity()
  return res
}
