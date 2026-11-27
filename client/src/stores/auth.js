import { reactive } from 'vue'

// Identity is populated only by the server. Browser storage is never an auth source.
export const authState = reactive({
  config: null,
  user: null,
  initialized: false,
  loading: false,
  error: null,
})

let unauthorizedHandler = null

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler
}

export function clearIdentity() {
  authState.user = null
  authState.initialized = false
  authState.error = null
}

export function notifyUnauthorized() {
  clearIdentity()
  // Fetch the current server mode again on the login screen after a deployment.
  authState.config = null
  unauthorizedHandler?.()
}

export function removeLegacyCredentials() {
  try {
    globalThis.localStorage?.removeItem('token')
    globalThis.localStorage?.removeItem('username')
  } catch {
    // Cookie authentication works even when browser storage is unavailable.
  }
}
