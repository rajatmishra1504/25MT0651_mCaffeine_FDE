// Who is logged in. Kept in sessionStorage so a page refresh keeps you signed in,
// but closing the tab signs you out (sensible on a shared office computer).
import { reactive } from 'vue'

const saved = JSON.parse(sessionStorage.getItem('po_session') || 'null')

export const auth = reactive({
  token: saved?.token || null,
  user: saved?.user || null,
})

export function setSession(token, user) {
  auth.token = token
  auth.user = user
  sessionStorage.setItem('po_session', JSON.stringify({ token, user }))
}

export function clearSession() {
  auth.token = null
  auth.user = null
  sessionStorage.removeItem('po_session')
}

// Role helpers for showing/hiding things in the UI.
// (The server enforces the real rules; these only decide what to display.)
export const isCreator = () => !!auth.user?.roles.includes('creator')
export const isApprover = () => !!auth.user?.roles.includes('approver')

// Tiny toast system for "Saved", "Approved", etc.
export const toasts = reactive([])
export function toast(message, type = 'ok') {
  const t = { id: Math.random(), message, type }
  toasts.push(t)
  setTimeout(() => {
    const i = toasts.findIndex((x) => x.id === t.id)
    if (i >= 0) toasts.splice(i, 1)
  }, type === 'error' ? 6000 : 3500)
}
