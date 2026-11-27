<!-- Coloured pill for a PO status, with a tooltip explaining what it means. -->
<script setup>
import { STATUS_HELP } from '../format'
defineProps({ status: String })
</script>

<template>
  <span class="badge" :class="status?.toLowerCase()" :title="STATUS_HELP[status]">{{ status }}</span>
</template>
