// Keep login return targets on this site, including after repeated URL decoding.
export function safeReturnPath(value, fallback = '/dashboard') {
  if (typeof value !== 'string' || !value || value.length > 4096) return fallback
  let decoded = value
  try {
    for (let i = 0; i < 5; i += 1) {
      if (!decoded.startsWith('/') || decoded.startsWith('//') || /[\\\u0000-\u001f\u007f]/.test(decoded)) return fallback
      const next = decodeURIComponent(decoded)
      if (next === decoded) break
      decoded = next
      if (i === 4) return fallback
    }
    const parsed = new URL(decoded, 'https://atp.invalid')
    if (parsed.origin !== 'https://atp.invalid') return fallback
    if (parsed.pathname.startsWith('//')) return fallback
    if (/^\/(?:login|init)(?:\/|$)/.test(parsed.pathname) || parsed.pathname.startsWith('/api/')) return fallback
    // Preserve encoded query parameters, while checking the decoded form above.
    const original = new URL(value, 'https://atp.invalid')
    return `${original.pathname}${original.search}${original.hash}`
  } catch {
    return fallback
  }
}

export function ssoLoginTarget(config, returnPath) {
  if (config?.mode !== 'sso' || !config.sso_login_enabled || config.sso_flow !== 'redirect') {
    throw new Error('当前单点登录方式尚未配置，请联系管理员')
  }
  // The browser starts with our own backend; only the backend chooses the IdP.
  if (config.sso_login_url !== '/api/auth/sso/login') throw new Error('登录入口配置无效')
  const query = new URLSearchParams({ next: safeReturnPath(returnPath) })
  return `${config.sso_login_url}?${query}`
}
