<!--
  One PO: details, check results, line items, the original PDF, the action history,
  and the buttons this user may use. Which buttons appear comes from `po.allowed`,
  which the SERVER computes; the server checks again when a button is clicked.
-->
<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { toast } from '../store'
import { ACTION_LABEL, STATUS_HELP, inr, showDate, showDateTime } from '../format'
import StatusBadge from '../components/StatusBadge.vue'
import StatusTrack from '../components/StatusTrack.vue'

const props = defineProps({ id: String })
const router = useRouter()

const po = ref(null)
const loading = ref(true)
const error = ref('')
const busy = ref(false)
const actionError = ref('')

// Reject dialog
const rejecting = ref(false)
const reason = ref('')
const reasonError = ref('')
// Approve confirmation
const confirmingApprove = ref(false)
const approveRemark = ref('')

async function load() {
  loading.value = true
  error.value = ''
  try {
    po.value = await api(`/api/pos/${props.id}`)
  } catch (e) {
    error.value = e.status === 404 ? "This PO doesn't exist, or you don't have access to it." : e.message
  } finally {
    loading.value = false
  }
}
load()

const lastRejection = computed(() => po.value?.history.filter((h) => h.action === 'REJECT').at(-1))

async function act(path, body, okMessage) {
  busy.value = true
  actionError.value = ''
  try {
    po.value = await api(`/api/pos/${po.value.id}/${path}`, { method: 'POST', json: body })
    toast(okMessage)
    return true
  } catch (e) {
    actionError.value = e.message
    if (e.status === 409) await load() // someone else changed it: show the latest state
    return false
  } finally {
    busy.value = false
  }
}

const submit = () => act('submit', {}, 'Submitted for approval.')

async function approve() {
  if (await act('approve', { remark: approveRemark.value }, `${po.value.po_number} approved.`)) {
    confirmingApprove.value = false
    approveRemark.value = ''
  }
}

async function reject() {
  reasonError.value = ''
  if (!reason.value.trim()) {
    reasonError.value = 'Please write a reason so the creator knows what to fix.'
    return
  }
  if (await act('reject', { reason: reason.value }, `${po.value.po_number} rejected. The creator will see your reason.`)) {
    rejecting.value = false
    reason.value = ''
  }
}

async function openPdf() {
  // Open the tab first (browsers block pop-ups opened after an await), then point it at the signed link.
  const win = window.open('', '_blank')
  try {
    const { url } = await api(`/api/pos/${po.value.id}/pdf`)
    if (win) win.location = url
    else location.assign(url)
  } catch (e) {
    win?.close()
    toast(e.message, 'error')
  }
}

const p = (path) => po.value?.checks?.problems?.[path]
</script>

<template>
  <div v-if="loading" class="muted pad">Loading…</div>
  <div v-else-if="error" class="card empty">
    <p>{{ error }}</p>
    <router-link to="/" class="btn">Back to the list</router-link>
  </div>

  <template v-else>
    <router-link to="/" class="back">← All POs</router-link>
    <div class="list-head">
      <h1>{{ po.po_number || 'PO (no number yet)' }} <StatusBadge :status="po.status" /></h1>
    </div>
    <p class="muted">{{ STATUS_HELP[po.status] }}</p>
    <StatusTrack :status="po.status" :history="po.history" />

    <!-- Status-specific notes -->
    <div v-if="po.status === 'REJECTED' && lastRejection" class="note warn">
      <strong>Rejected by {{ lastRejection.by.full_name }}</strong> on {{ showDateTime(lastRejection.at) }}:
      “{{ lastRejection.remark }}”
    </div>
    <div v-if="po.status === 'SUBMITTED' && po.allowed.is_owner && !po.allowed.approve" class="note">
      You raised this PO, so another approver has to decide it.
    </div>

    <!-- Actions -->
    <div class="actions">
      <router-link v-if="po.allowed.edit" :to="`/pos/${po.id}/edit`" class="btn">✏️ Edit</router-link>
      <button v-if="po.allowed.submit" class="btn primary" :disabled="busy || !po.checks.ok"
              :title="po.checks.ok ? '' : 'Fix the problems below first'" @click="submit">
        {{ po.status === 'REJECTED' ? 'Resubmit for approval' : 'Submit for approval' }}
      </button>
      <button v-if="po.allowed.approve" class="btn success" :disabled="busy" @click="confirmingApprove = true">✅ Approve</button>
      <button v-if="po.allowed.reject" class="btn danger" :disabled="busy" @click="rejecting = true">❌ Reject</button>
      <button v-if="po.has_pdf" class="btn ghost" @click="openPdf">📎 Open original PDF</button>
    </div>
    <p v-if="actionError" class="error-box" role="alert">{{ actionError }}</p>
    <p v-if="po.allowed.submit && !po.checks.ok" class="error-box">
      This PO can't be submitted until the problems marked below are fixed. Click <strong>Edit</strong> to fix them.
    </p>

    <!-- Summary -->
    <section class="card">
      <div class="grid4">
        <div><div class="muted small">PO number</div><div :class="{ 'bad-text': p('po_number') }">{{ po.po_number || '—' }}</div></div>
        <div><div class="muted small">PO date</div><div :class="{ 'bad-text': p('po_date') }">{{ showDate(po.po_date) }}</div></div>
        <div class="span2"><div class="muted small">Vendor</div><div :class="{ 'bad-text': p('vendor_name') }">{{ po.vendor_name || '—' }}</div></div>
        <div><div class="muted small">Raised by</div><div>{{ po.created_by.full_name }}</div></div>
        <div><div class="muted small">Data entry</div><div>{{ po.extraction_method === 'manual' ? 'Typed by hand' : po.extraction_method === 'text_layer' ? 'Read from PDF text' : po.extraction_method === 'ocr' ? 'Read with OCR (scan)' : po.extraction_method }}</div></div>
        <div class="span2"><div class="muted small">Original PDF</div><div>{{ po.pdf_filename || 'None attached' }}</div></div>
      </div>
    </section>

    <!-- Totals + checks -->
    <section class="card">
      <h2>Totals and checks</h2>
      <div class="grid4">
        <div class="stat"><div class="muted small">PO total (printed)</div>
          <div class="big" :class="{ 'bad-text': p('document_total') }">{{ inr(po.document_total) }}</div></div>
        <div class="stat"><div class="muted small">Line items add up to</div>
          <div class="big">{{ inr(po.checks.calculated_total) }}</div></div>
        <div class="stat span2">
          <div v-if="po.checks.ok" class="ok-text">✅ All checks pass.</div>
          <ul v-else class="problems">
            <li v-for="(msg, field) in po.checks.problems" :key="field" class="bad-text">⚠️ {{ msg }}</li>
          </ul>
          <div v-for="w in po.checks.warnings" :key="w" class="warn-text small">ℹ️ {{ w }}</div>
        </div>
      </div>
    </section>

    <!-- Line items -->
    <section class="card">
      <h2>Line items ({{ po.line_items.length }})</h2>
      <div v-if="!po.line_items.length" class="muted">No line items.</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead><tr><th>#</th><th>SKU</th><th>Description</th><th class="num">Qty</th>
            <th class="num">Unit price</th><th class="num">Line total</th></tr></thead>
          <tbody>
            <tr v-for="(li, i) in po.line_items" :key="i">
              <td class="muted">{{ i + 1 }}</td>
              <td>{{ li.sku || '—' }}</td>
              <td>{{ li.description || '—' }}</td>
              <td class="num" :class="{ 'bad-text': p(`line_items.${i}.quantity`) }">{{ li.quantity ?? '—' }}</td>
              <td class="num" :class="{ 'bad-text': p(`line_items.${i}.unit_price`) }">{{ inr(li.unit_price) }}</td>
              <td class="num" :class="{ 'bad-text': p(`line_items.${i}.line_total`) }" :title="p(`line_items.${i}.line_total`) || ''">
                {{ inr(li.line_total) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- History -->
    <section class="card">
      <h2>Action history</h2>
      <p class="muted small">Every step is recorded with who and when. Entries can't be edited or deleted.</p>
      <ol class="timeline">
        <li v-for="h in po.history.slice().reverse()" :key="h.id" :class="h.action.toLowerCase()">
          <div><strong>{{ ACTION_LABEL[h.action] || h.action }}</strong> by {{ h.by?.full_name }}
            <span class="muted">({{ h.by?.username }})</span></div>
          <div class="muted small">{{ showDateTime(h.at) }}
            <span v-if="h.from_status && h.from_status !== h.to_status"> · {{ h.from_status }} → {{ h.to_status }}</span></div>
          <div v-if="h.remark" class="remark">“{{ h.remark }}”</div>
        </li>
      </ol>
    </section>

    <!-- Approve dialog -->
    <div v-if="confirmingApprove" class="modal-bg" @click.self="confirmingApprove = false">
      <div class="modal card">
        <h2>Approve {{ po.po_number }}?</h2>
        <p>This approves payment of <strong>{{ inr(po.document_total) }}</strong> to <strong>{{ po.vendor_name }}</strong>.
          Approval is final.</p>
        <label>Note (optional)<input v-model="approveRemark" maxlength="1000" placeholder="e.g. Rates checked against quote" /></label>
        <p v-if="actionError" class="error-box">{{ actionError }}</p>
        <div class="actions">
          <button class="btn ghost" @click="confirmingApprove = false">Cancel</button>
          <button class="btn success" :disabled="busy" @click="approve">{{ busy ? 'Approving…' : 'Yes, approve' }}</button>
        </div>
      </div>
    </div>

    <!-- Reject dialog -->
    <div v-if="rejecting" class="modal-bg" @click.self="rejecting = false">
      <div class="modal card">
        <h2>Reject {{ po.po_number }}</h2>
        <p class="muted">The creator will see this reason and fix the same PO.</p>
        <label :class="{ invalid: reasonError }">Reason *
          <textarea v-model="reason" rows="3" maxlength="1000" autofocus placeholder="e.g. Unit price of MC-001 should be ₹112 as per the contract"></textarea>
          <span v-if="reasonError" class="field-error">{{ reasonError }}</span>
        </label>
        <p v-if="actionError" class="error-box">{{ actionError }}</p>
        <div class="actions">
          <button class="btn ghost" @click="rejecting = false">Cancel</button>
          <button class="btn danger" :disabled="busy" @click="reject">{{ busy ? 'Rejecting…' : 'Reject PO' }}</button>
        </div>
      </div>
    </div>
  </template>
</template>
