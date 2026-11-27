<!--
  The PO's journey as a track: Drafted → Submitted → Approved (or Rejected).
  Used on every PO page (with who/when from the action history) and on the login
  page (as a static picture of how the workflow goes).
-->
<script setup>
import { computed } from 'vue'

const props = defineProps({
  status: { type: String, default: 'DRAFT' },
  history: { type: Array, default: () => [] },
  compact: Boolean,
})

const last = (...actions) => [...props.history].reverse().find((h) => actions.includes(h.action))

function when(h) {
  if (!h) return ''
  const d = new Date(h.at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
  return `${h.by?.full_name || ''}, ${d}`
}

const steps = computed(() => {
  const s = props.status
  const rejected = s === 'REJECTED'
  const decided = s === 'APPROVED' || rejected
  return [
    { key: 'draft', label: 'Drafted', state: 'done', note: when(last('CREATE')) },
    {
      key: 'submitted',
      label: last('RESUBMIT') && !rejected ? 'Resubmitted' : 'Submitted',
      state: s === 'DRAFT' ? 'todo' : 'done',
      note: when(last('SUBMIT', 'RESUBMIT')),
    },
    {
      key: 'decision',
      label: rejected ? 'Rejected' : s === 'APPROVED' ? 'Approved' : 'Finance decision',
      state: decided ? (rejected ? 'bad' : 'done') : s === 'SUBMITTED' ? 'now' : 'todo',
      note: decided ? when(last('APPROVE', 'REJECT')) : s === 'SUBMITTED' ? 'Waiting for an approver' : '',
    },
  ]
})
</script>

<template>
  <ol class="track" :class="{ compact }" :aria-label="`PO status: ${status}`">
    <li v-for="st in steps" :key="st.key" :class="st.state">
      <span class="bean" aria-hidden="true"></span>
      <span class="step-label">{{ st.label }}</span>
      <span v-if="!compact && st.note" class="step-note">{{ st.note }}</span>
    </li>
  </ol>
</template>
