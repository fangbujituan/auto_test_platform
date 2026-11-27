import axios from 'axios'
import { ElMessage } from 'element-plus'
import { notifyUnauthorized } from '../stores/auth'

export const csrfClient = axios.create({ baseURL: '/api', timeout: 10000, withCredentials: true })
let csrfToken = null
let csrfPromise = null
let csrfGeneration = 0

export function resetCsrfToken() {
  csrfToken = null
  csrfPromise = null
  csrfGeneration += 1
}

export async function getCsrfToken() {
  if (csrfToken) return csrfToken
  if (!csrfPromise) {
    const generation = csrfGeneration
    const pending = csrfClient.get('/auth/csrf').then(response => {
      const token = response.data?.data?.csrf_token
      if (response.data?.code !== 0 || typeof token !== 'string' || !token) throw new Error('无法获取请求校验信息，请刷新后重试')
      if (generation !== csrfGeneration) throw new Error('登录状态已变化，请重新操作')
      csrfToken = token
      return token
    }).finally(() => {
      if (csrfPromise === pending) csrfPromise = null
    })
    csrfPromise = pending
  }
  return csrfPromise
}

export function handleAuthFailure(status, { skipAuthRedirect = false } = {}) {
  if (status === 401) {
    resetCsrfToken()
    if (!skipAuthRedirect) notifyUnauthorized()
  }
}

const service = axios.create({
  baseURL: '/api',
  timeout: 10000,
  withCredentials: true,
})

// 请求拦截器
service.interceptors.request.use(
  async config => {
    if (config.signal?.aborted) throw new axios.CanceledError()
    if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase())) {
      config.headers['X-CSRF-Token'] = await getCsrfToken()
    }
    return config
  },
  error => {
    return Promise.reject(error)
  }
)

// 响应拦截器
service.interceptors.response.use(
  response => {
    const res = response.data
    
    // 如果响应中有error字段，说明是错误响应
    if (res.error) {
      if (!response.config.silentError) ElMessage.error(res.error || '请求失败')
      return Promise.reject(new Error(res.error || '请求失败'))
    }
    
    // 如果响应有code字段且不为0，说明是错误
    if (res.code !== undefined && res.code !== 0) {
      if (!response.config.silentError) ElMessage.error(res.message || '请求失败')
      return Promise.reject(new Error(res.message || '请求失败'))
    }
    
    // 直接返回响应数据
    return res
  },
  error => {
    if (axios.isCancel(error)) return Promise.reject(error)
    const res = error.response?.data
    handleAuthFailure(error.response?.status, error.config)
    if (res?.error_code === 'CSRF_INVALID' || res?.error_code === 'CSRF_FAILED') resetCsrfToken()
    const message = res?.message || res?.error || error.message || '网络错误'
    if (!error.config?.silentError) ElMessage.error(message)
    return Promise.reject(error)
  }
)

export default service
