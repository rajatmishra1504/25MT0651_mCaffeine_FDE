<!--
  Home page. Tabs depend on your roles:
    Creator  -> "My POs"
    Approver -> "Waiting for decision" (the Finance Manager's clean list) and "Decided"
    lead1 (both) sees all three.
  The server decides which POs come back; this page only picks which list to ask for.
-->
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api } from '../api'
import { auth, isApprover, isCreator } from '../store'
import { inr, showDate, showDateTime } from '../format'
import StatusBadge from '../components/StatusBadge.vue'

const route = useRoute()
const router = useRouter()

const tabs = computed(() => {
  const t = []
  if (isApprover()) t.push({ key: 'queue', label: 'Waiting for decision' })
  if (isCreator()) t.push({ key: 'mine', label: 'My POs' })
  if (isApprover()) t.push({ key: 'decided', label: 'Decided' })
  return t
})

const tab = ref(tabs.value.some((t) => t.key === route.query.tab) ? route.query.tab : tabs.value[0]?.key)
const search = ref('')
const status = ref('')
const items = ref([])
const loading = ref(true)

// Counts of every PO this user can see, by status. Clicking one jumps to that list.
const counts = ref({})
async function loadCounts() {
  try {
    const all = (await api('/api/pos?view=all')).items
    counts.value = all.reduce((c, p) => ({ ...c, [p.status]: (c[p.status] || 0) + 1 }), {})
  } catch {
    counts.value = {}
  }
}
loadCounts()

const summary = computed(() => [
  { status: 'DRAFT', label: 'Drafts', show: isCreator() },
  { status: 'SUBMITTED', label: isApprover() ? 'Waiting for a decision' : 'With Finance', show: true },
  { status: 'APPROVED', label: 'Approved', show: true },
  { status: 'REJECTED', label: 'Sent back', show: true },
].filter((x) => x.show))

function jumpTo(st) {
  if (st === 'SUBMITTED' && isApprover()) tab.value = 'queue'
  else if ((st === 'APPROVED' || st === 'REJECTED') && isApprover()) tab.value = 'decided'
  else tab.value = 'mine'
  setTimeout(() => (status.value = st === 'SUBMITTED' && isApprover() ? '' : st))
}
const error = ref('')

async function load() {
  loading.value = true
  error.value = ''
  const params = new URLSearchParams({ view: tab.value })
  if (search.value.trim()) params.set('q', search.value.trim())
  if (status.value) params.set('status', status.value)
  try {
    items.value = (await api(`/api/pos?${params}`)).items
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

// Reload when the tab or filter changes; wait a moment while typing in search.
let timer
watch(tab, (t) => {
  status.value = ''
  router.replace({ query: { tab: t } })
  load()
})
watch(status, load)
watch(search, () => {
  clearTimeout(timer)
  timer = setTimeout(load, 300)
})
load()

const emptyText = computed(() => ({
  queue: 'Nothing is waiting for a decision. 🎉',
  mine: "You haven't raised any POs yet. Click “New PO” to start.",
  decided: 'No approved or rejected POs yet.',
}[tab.value]))
</script>

<template>
  <div class="list-head">
    <h1>Purchase orders</h1>
    <router-link v-if="isCreator()" to="/pos/new" class="btn primary">+ New PO</router-link>
  </div>

  <div class="summary" role="list">
    <button v-for="x in summary" :key="x.status" class="summary-item" :class="x.status.toLowerCase()" role="listitem"
            @click="jumpTo(x.status)">
      <span class="summary-count">{{ counts[x.status] || 0 }}</span>
      <span class="summary-label">{{ x.label }}</span>
    </button>
  </div>

  <nav class="tabs">
    <button v-for="t in tabs" :key="t.key" :class="{ active: tab === t.key }" @click="tab = t.key">
      {{ t.label }}
    </button>
  </nav>

  <div class="filters">
    <input v-model="search" type="search" placeholder="Search PO number or vendor…" />
    <select v-if="tab === 'mine'" v-model="status">
      <option value="">All statuses</option>
      <option>DRAFT</option><option>SUBMITTED</option><option>APPROVED</option><option>REJECTED</option>
    </select>
    <select v-if="tab === 'decided'" v-model="status">
      <option value="">Approved and rejected</option>
      <option>APPROVED</option><option>REJECTED</option>
    </select>
  </div>

  <p v-if="error" class="error-box">{{ error }} <button class="btn small" @click="load">Retry</button></p>
  <div v-else-if="loading" class="muted pad">Loading…</div>
  <div v-else-if="!items.length" class="card empty">{{ emptyText }}</div>

  <div v-else class="card table-wrap">
    <table class="table clickable">
      <thead>
        <tr>
          <th>PO number</th><th>Vendor</th><th>PO date</th><th class="num">PO total</th>
          <th>Status</th><th v-if="tab !== 'mine'">Raised by</th><th>Last change</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="po in items" :key="po.id" @click="router.push(`/pos/${po.id}`)" tabindex="0"
            @keyup.enter="router.push(`/pos/${po.id}`)">
          <td><strong>{{ po.po_number || '(no number yet)' }}</strong></td>
          <td>{{ po.vendor_name || '—' }}</td>
          <td>{{ showDate(po.po_date) }}</td>
          <td class="num">
            {{ inr(po.document_total) }}
            <span v-if="po.totals_match === false" class="warn-dot" title="Line items don't add up to the PO total">⚠️</span>
          </td>
          <td><StatusBadge :status="po.status" /></td>
          <td v-if="tab !== 'mine'">
            {{ po.created_by.full_name }}
            <span v-if="po.created_by.username === auth.user.username" class="tag">You</span>
          </td>
          <td class="muted small">{{ showDateTime(po.updated_at) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
  <p v-if="tab === 'queue' && items.some((p) => p.allowed.is_owner)" class="muted small">
    POs marked “You” were raised by you, so another approver has to decide them.
  </p>
</template>
