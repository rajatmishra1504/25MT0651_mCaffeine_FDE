// One place for every call to the backend.
// - Adds the login token to each request.
// - Turns server errors into a friendly message (never a stack trace).
// - If the server takes long (Render's free tier "wakes up" in 30-60 s after being idle),
//   it tells the user what's happening instead of looking frozen.
import { reactive } from 'vue'
import { auth, clearSession } from './store'

// Shared UI state the header reads to show a "waking up" banner.
export const network = reactive({ slow: false, pending: 0 })

export class ApiError extends Error {
  constructor(message, status, body = {}) {
    super(message)
    this.status = status
    this.code = body.code
    this.fields = body.fields || {} // field path -> message, used to highlight inputs
  }
}

// quiet: true = don't show the "waking up" banner for this call. Used for reading a PDF,
// which can legitimately take a while (OCR) and already shows its own progress message.
export async function api(path, { method = 'GET', json, form, quiet = false } = {}) {
  const headers = {}
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`
  let body
  if (form) body = form // FormData: the browser sets the multipart header itself
  else if (json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(json)
  }

  network.pending++
  const slowTimer = quiet ? null : setTimeout(() => (network.slow = true), 4000)
  let res
  try {
    res = await fetch(path, { method, headers, body })
  } catch {
    throw new ApiError("Can't reach the server. Check your internet connection and try again.", 0)
  } finally {
    clearTimeout(slowTimer)
    network.pending--
    if (network.pending === 0) network.slow = false
  }

  let data = {}
  try {
    data = await res.json()
  } catch {
    /* not JSON (e.g. a proxy error page) */
  }

  if (res.status === 401 && path !== '/api/auth/login') {
    // Session missing or expired: go back to the login page.
    clearSession()
    if (location.pathname !== '/login') location.assign(`/login?next=${encodeURIComponent(location.pathname)}`)
  }
  if (!res.ok) {
    const fallback = res.status >= 500
      ? 'Something went wrong on our side. Please try again in a moment.'
      : 'That request could not be completed.'
    throw new ApiError(data.error || fallback, res.status, data)
  }
  return data
}
