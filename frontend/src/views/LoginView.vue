<script setup>
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { setSession } from '../store'

const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)
const showPassword = ref(false)

// The four test accounts from the brief. Clicking one fills the username only.
const testUsers = [
  { u: 'creator1', note: 'Creator' },
  { u: 'creator2', note: 'Creator' },
  { u: 'approver1', note: 'Approver' },
  { u: 'lead1', note: 'Creator + Approver' },
]

async function submit() {
  error.value = ''
  if (!username.value.trim() || !password.value) {
    error.value = 'Please enter your username and password.'
    return
  }
  busy.value = true
  try {
    const data = await api('/api/auth/login', {
      method: 'POST',
      json: { username: username.value.trim(), password: password.value },
    })
    setSession(data.token, data.user)
    const next = route.query.next
    router.replace(typeof next === 'string' && next.startsWith('/') ? next : '/')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-wrap">
    <form class="card login" @submit.prevent="submit" novalidate>
      <h1>📄 PO Desk</h1>
      <p class="muted">Purchase orders for PEP Brands: upload, check, approve.</p>

      <label>Username
        <input v-model="username" autocomplete="username" autofocus placeholder="e.g. creator1" />
      </label>
      <label>Password
        <div class="pw">
          <input v-model="password" :type="showPassword ? 'text' : 'password'" autocomplete="current-password" />
          <button type="button" class="btn ghost small" @click="showPassword = !showPassword">
            {{ showPassword ? 'Hide' : 'Show' }}
          </button>
        </div>
      </label>

      <p v-if="error" class="error-box" role="alert">{{ error }}</p>
      <button class="btn primary wide" :disabled="busy">{{ busy ? 'Signing in…' : 'Sign in' }}</button>

      <div class="test-users">
        <div class="muted small">Test accounts (password is in the README):</div>
        <button v-for="t in testUsers" :key="t.u" type="button" class="chip" @click="username = t.u">
          {{ t.u }} <span class="muted">· {{ t.note }}</span>
        </button>
      </div>
    </form>
  </div>
</template>
