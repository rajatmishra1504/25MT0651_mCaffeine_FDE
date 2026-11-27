<!-- The frame around every page: top bar with the user's name and roles, toasts, and the page itself. -->
<script setup>
import { useRouter } from 'vue-router'
import { auth, clearSession, toasts } from './store'
import { network } from './api'

const router = useRouter()

function logout() {
  clearSession()
  router.push('/login')
}
</script>

<template>
  <header v-if="auth.user" class="topbar">
    <router-link to="/" class="brand">📄 PO Desk <span class="muted">· PEP Brands</span></router-link>
    <div class="who">
      <span class="name">{{ auth.user.full_name }}</span>
      <span v-for="r in auth.user.roles" :key="r" class="role" :class="r">{{ r === 'creator' ? 'Creator' : 'Approver' }}</span>
      <button class="btn ghost small" @click="logout">Sign out</button>
    </div>
  </header>

  <!-- Render's free tier sleeps when idle; the first request can take up to a minute. -->
  <div v-if="network.slow" class="banner">
    ⏳ The server is waking up (this can take up to a minute after a quiet period). Please wait…
  </div>

  <main class="page">
    <router-view />
  </main>

  <div class="toasts" aria-live="polite">
    <div v-for="t in toasts" :key="t.id" class="toast" :class="t.type">{{ t.message }}</div>
  </div>
</template>
