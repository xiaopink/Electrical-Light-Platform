/** 全局 API 封装：统一携带同源 Cookie，并拦截 401 自动触发登出态。 */

let unauthorizedHandler = null

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn
}

export function extractErrorMessage(data, fallback = '请求失败') {
  const detail = data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object') {
    if (typeof detail.message === 'string' && detail.message) return detail.message
    if (typeof detail.detail === 'string' && detail.detail) return detail.detail
  }
  return fallback
}

export async function apiFetch(url, options = {}) {
  const { skipAuthRedirect = false, ...rest } = options
  const response = await fetch(url, {
    credentials: 'same-origin',
    ...rest,
  })
  if (response.status === 401 && !skipAuthRedirect && unauthorizedHandler) {
    unauthorizedHandler()
  }
  return response
}

export async function apiJson(url, options = {}) {
  const response = await apiFetch(url, options)
  let data = {}
  try {
    data = await response.json()
  } catch {
    data = {}
  }
  if (!response.ok) {
    const err = new Error(extractErrorMessage(data, `请求失败（${response.status}）`))
    err.status = response.status
    err.data = data
    throw err
  }
  return data
}
