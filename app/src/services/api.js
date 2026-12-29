import axios from 'axios'

const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE || '/api',
  timeout: 20000
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('dmse_access')
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

let refreshingPromise = null

const NO_REFRESH_PATHS = ['/auth/login/', '/auth/guest/', '/auth/refresh/']

api.interceptors.response.use(
  (resp) => resp,
  async (error) => {
    const original = error.config || {}
    const url = original.url || ''
    const isAuthCall = NO_REFRESH_PATHS.some((p) => url.includes(p))

    if (error.response?.status === 401 && !original._retry && !isAuthCall) {
      const refresh = localStorage.getItem('dmse_refresh')
      if (refresh) {
        original._retry = true
        try {
          if (!refreshingPromise) {
            refreshingPromise = axios.post('/api/auth/refresh/', { refresh }).finally(() => {
              refreshingPromise = null
            })
          }
          const res = await refreshingPromise
          localStorage.setItem('dmse_access', res.data.access)
          if (res.data.refresh) {
            localStorage.setItem('dmse_refresh', res.data.refresh)
          }
          original.headers.Authorization = `Bearer ${res.data.access}`
          return api(original)
        } catch {
          localStorage.removeItem('dmse_access')
          localStorage.removeItem('dmse_refresh')
          localStorage.removeItem('dmse_user')
        }
      }
    }
    return Promise.reject(error)
  }
)

export default api

export async function fetchAllPages(url, params = {}) {
  const results = []
  let page = 1
  const pageSize = params.page_size || 1000
  const maxPages = 20

  while (page <= maxPages) {
    const { data } = await api.get(url, {
      params: { ...params, page, page_size: pageSize }
    })
    if (Array.isArray(data)) {
      return data
    }
    const items = data?.results || []
    results.push(...items)
    if (!data?.next || items.length === 0) {
      break
    }
    page += 1
  }
  return results
}

export function extractErrorMessage(err, fallback = 'Request failed') {
  const data = err?.response?.data
  if (!data) return err?.message || fallback
  if (typeof data === 'string') return data
  if (data.detail) return Array.isArray(data.detail) ? data.detail.join(', ') : String(data.detail)
  const firstKey = Object.keys(data).find((k) => k !== 'status_code' && k !== 'code')
  if (firstKey) {
    const val = data[firstKey]
    return `${firstKey}: ${Array.isArray(val) ? val.join(', ') : val}`
  }
  return fallback
}

export function extractAuthError(err) {
  if (!err?.response) {
    return {
      title: 'Connection Error',
      message: 'Unable to reach the inventory server. Check your network connection and try again.',
      code: 'network_error',
      tone: 'warning'
    }
  }
  const status = err.response.status
  const data = err.response.data || {}
  const code = data.code || ''
  const detail = data.detail ? (Array.isArray(data.detail) ? data.detail.join(' ') : String(data.detail)) : ''

  if (status === 423 || code === 'account_locked') {
    const mins = data.retry_after_seconds ? Math.ceil(Number(data.retry_after_seconds) / 60) : null
    return {
      title: 'Account Temporarily Locked',
      message: detail || `Too many failed sign-in attempts.${mins ? ` Please wait about ${mins} minute(s) or contact a Technical Officer / Sys Admin.` : ' Please try again later or contact an administrator.'}`,
      code: 'account_locked',
      tone: 'warning'
    }
  }
  if (status === 403 && code === 'account_disabled') {
    return {
      title: 'Account Disabled',
      message: detail || 'This account has been deactivated by an administrator. Contact DMSE staff for assistance.',
      code: 'account_disabled',
      tone: 'negative'
    }
  }
  if (status === 429) {
    return {
      title: 'Too Many Requests',
      message: detail || 'Too many sign-in attempts in a short time. Please wait a moment and try again.',
      code: 'rate_limited',
      tone: 'warning'
    }
  }
  if (status === 401 || code === 'invalid_credentials') {
    return {
      title: 'Invalid Credentials',
      message: 'Invalid username or password. Please verify your credentials and try again.',
      code: 'invalid_credentials',
      tone: 'negative'
    }
  }
  if (status >= 500) {
    return {
      title: 'Server Error',
      message: 'The authentication service encountered an unexpected error. Please try again shortly or contact IT support.',
      code: 'server_error',
      tone: 'negative'
    }
  }
  return {
    title: 'Sign-In Failed',
    message: extractErrorMessage(err, 'Unable to sign in right now. Please try again.'),
    code: code || 'auth_error',
    tone: 'negative'
  }
}
