<!--
  Create or edit a PO (Creator only; the server refuses edits outside DRAFT/REJECTED anyway).

  How the checks work here:
  - As you type, the form sends the values to POST /api/pos/validate (nothing is saved).
    The server runs the SAME checks it will run on submit, and we highlight every field
    it complains about, with the reason underneath.
  - "Save draft" saves even if some checks fail (you may still be fixing it).
  - "Save & submit" saves, then submits. The server re-checks and refuses if anything is wrong.

  Part 1 (reading PDFs): choosing a PDF sends it to POST /api/pos/extract. The server reads the
  text layer (or OCR for a scan) and we pre-fill the form. Nothing is saved until "Save draft".
  If the PDF can't be read we say so and leave the form empty for typing by hand.
-->
<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRouter } from 'vue-router'
import { api } from '../api'
import { toast } from '../store'
import { inr, showDate } from '../format'

const props = defineProps({ id: String })
const router = useRouter()
const isEdit = computed(() => !!props.id)

const MAX_PDF = 5 * 1024 * 1024
const emptyRow = () => ({ sku: '', description: '', quantity: '', unit_price: '', line_total: '' })

const form = reactive({ po_number: '', po_date: '', vendor_name: '', document_total: '', line_items: [emptyRow()] })
const existing = ref(null) // the PO as loaded (edit mode)
const file = ref(null) // newly chosen PDF
const fileError = ref('')
const dragOver = ref(false)

// PDF reading (Part 1)
const reading = ref(false)
const extraction = ref(null) // last result from /api/pos/extract
const extractionMethod = ref('manual') // saved with the PO: manual | text_layer | ocr
const fromPdf = ref(new Set()) // which fields were filled from the PDF (shown with a coloured left edge)

const checks = ref(null) // last result from /validate
const serverFields = ref({}) // errors from a failed save/submit
const loading = ref(isEdit.value)
const saving = ref(false)
const pageError = ref('')
const dirty = ref(false)

// --------------------------------------------------------------- loading ---
onMounted(async () => {
  if (!isEdit.value) return
  try {
    const po = await api(`/api/pos/${props.id}`)
    if (!po.allowed.edit) {
      toast(`This PO is ${po.status} and can't be edited.`, 'error')
      return router.replace(`/pos/${po.id}`)
    }
    existing.value = po
    extractionMethod.value = po.extraction_method || 'manual'
    Object.assign(form, {
      po_number: po.po_number || '',
      po_date: po.po_date ? showDate(po.po_date) : '', // server sends ISO; we show DD-MM-YYYY
      vendor_name: po.vendor_name || '',
      document_total: po.document_total || '',
      line_items: po.line_items.length ? po.line_items.map((li) => ({ ...emptyRow(), ...nullsToEmpty(li) })) : [emptyRow()],
    })
    await validate()
    dirty.value = false
  } catch (e) {
    pageError.value = e.message
  } finally {
    loading.value = false
  }
})

function nullsToEmpty(obj) {
  return Object.fromEntries(Object.entries(obj).map(([k, v]) => [k, v ?? '']))
}

// ----------------------------------------------------- payload + indices ---
// Completely empty rows are not sent, so the server's "line_items.3" may be our row 4.
// rowIndexMap[serverIndex] = our row index, used to put each error on the right row.
const isBlankRow = (r) => ['sku', 'description', 'quantity', 'unit_price', 'line_total'].every((k) => !String(r[k] ?? '').trim())
const rowIndexMap = computed(() => form.line_items.map((r, i) => (isBlankRow(r) ? -1 : i)).filter((i) => i >= 0))

function payload() {
  return {
    id: existing.value?.id,
    po_number: form.po_number,
    po_date: form.po_date,
    vendor_name: form.vendor_name,
    document_total: form.document_total,
    line_items: form.line_items.filter((r) => !isBlankRow(r)),
    extraction_method: extractionMethod.value,
  }
}

// ------------------------------------------------------------ live checks ---
let timer
watch(form, () => {
  dirty.value = true
  touched.value = true
  serverFields.value = {}
  clearTimeout(timer)
  timer = setTimeout(validate, 500)
}, { deep: true })

async function validate() {
  try {
    checks.value = await api('/api/pos/validate', { method: 'POST', json: payload() })
  } catch {
    /* live checks are a convenience; a failure here must not block typing */
  }
}

// All problems keyed by OUR field paths (row indexes translated back).
const problems = computed(() => {
  const raw = { ...(checks.value?.problems || {}), ...serverFields.value }
  const out = {}
  for (const [k, v] of Object.entries(raw)) {
    const m = k.match(/^line_items\.(\d+)\.(.+)$/)
    if (m) out[`line_items.${rowIndexMap.value[+m[1]] ?? m[1]}.${m[2]}`] = v
    else out[k] = v
  }
  return out
})
// On a brand-new empty form, don't paint everything red before the user has typed anything.
const touched = ref(isEdit.value)
const err = (path) => (touched.value ? problems.value[path] : undefined)
const problemCount = computed(() => Object.keys(problems.value).length)

// -------------------------------------------------------------- line items ---
function addRow() {
  form.line_items.push(emptyRow())
}
function removeRow(i) {
  form.line_items.splice(i, 1)
  if (!form.line_items.length) form.line_items.push(emptyRow())
}

// Parse "₹1,200.50" -> 120050 paise for the helper below (display only; the server does the real maths).
function toPaise(v) {
  const s = String(v ?? '').replace(/₹|INR|Rs\.?|,|\s/gi, '')
  if (!/^\d+(\.\d{1,2})?$/.test(s)) return null
  const [r, p = ''] = s.split('.')
  return Number(r) * 100 + Number(p.padEnd(2, '0'))
}
function paiseToText(p) {
  return `${Math.floor(p / 100)}.${String(p % 100).padStart(2, '0')}`
}
// qty x unit price, shown as a grey hint inside the empty "Line total" box.
function computedTotal(row) {
  const q = Number(String(row.quantity).replace(/,/g, ''))
  const p = toPaise(row.unit_price)
  return q > 0 && p !== null && Number.isFinite(q) ? paiseToText(Math.round(q * p)) : ''
}
// Leaving the line-total box EMPTY fills in the hint. If the user typed a value we never
// touch it: a typed value that disagrees with qty x price is exactly what the check must flag.
function autoFillTotal(row) {
  if (!String(row.line_total).trim()) row.line_total = computedTotal(row)
}

// ---------------------------------------------------------------- the PDF ---
function pickFile(f) {
  fileError.value = ''
  if (!f) return
  if (f.type && f.type !== 'application/pdf' && !f.name.toLowerCase().endsWith('.pdf')) {
    fileError.value = 'Please choose a PDF file.'
    return
  }
  if (f.size > MAX_PDF) {
    fileError.value = `That file is ${(f.size / 1048576).toFixed(1)} MB. The limit is 5 MB.`
    return
  }
  file.value = f
  dirty.value = true
  // A brand-new, still-empty form: read the PDF straight away.
  // If the user has already typed something, ask before replacing it.
  if (formIsEmpty() || confirm('Fill the form from this PDF? This replaces what you have typed.')) readPdf()
}

function formIsEmpty() {
  return !form.po_number && !form.po_date && !form.vendor_name && !form.document_total &&
    form.line_items.every(isBlankRow)
}

async function readPdf() {
  if (!file.value) return
  reading.value = true
  extraction.value = null
  try {
    const fd = new FormData()
    fd.append('file', file.value)
    const r = await api('/api/pos/extract', { method: 'POST', form: fd, quiet: true })
    extraction.value = r
    if (!r.readable) {
      extractionMethod.value = 'manual'
      fromPdf.value = new Set()
      return // leave the form as it is: never fill it with garbage
    }
    const f = r.fields
    Object.assign(form, {
      po_number: f.po_number || '',
      po_date: f.po_date || '',
      vendor_name: f.vendor_name || '',
      document_total: f.document_total || '',
      line_items: f.line_items?.length ? f.line_items.map((li) => ({ ...emptyRow(), ...li })) : [emptyRow()],
    })
    extractionMethod.value = r.extraction_method
    fromPdf.value = new Set([
      ...['po_number', 'po_date', 'vendor_name', 'document_total'].filter((k) => f[k]),
      ...(f.line_items?.length ? ['lines'] : []),
    ])
    if (r.checks) checks.value = r.checks
    touched.value = true
  } catch (e) {
    extraction.value = { readable: false, message: e.message }
    if (e.fields?.file) fileError.value = e.fields.file
  } finally {
    reading.value = false
  }
}
function onDrop(e) {
  dragOver.value = false
  pickFile(e.dataTransfer.files[0])
}

// ------------------------------------------------------------- save/submit ---
async function save(andSubmit) {
  pageError.value = ''
  serverFields.value = {}
  saving.value = true
  try {
    const fd = new FormData()
    fd.append('data', JSON.stringify(payload()))
    if (file.value) fd.append('file', file.value)
    const po = isEdit.value
      ? await api(`/api/pos/${existing.value.id}`, { method: 'PUT', form: fd })
      : await api('/api/pos', { method: 'POST', form: fd })
    dirty.value = false
    if (andSubmit) {
      try {
        await api(`/api/pos/${po.id}/submit`, { method: 'POST', json: {} })
        toast(`${po.po_number} submitted for approval.`)
      } catch (e) {
        // Saved but not submitted: open the saved draft so the user sees the problems.
        toast(`Saved as draft, but not submitted: ${e.message}`, 'error')
      }
    } else {
      toast('Draft saved.')
    }
    router.push(`/pos/${po.id}`)
  } catch (e) {
    pageError.value = e.message
    touched.value = true
    serverFields.value = e.fields || {}
    if (e.fields?.file) fileError.value = e.fields.file
    window.scrollTo({ top: 0, behavior: 'smooth' })
  } finally {
    saving.value = false
  }
}

// ------------------------------------------------- don't lose unsaved work ---
const beforeUnload = (e) => {
  if (dirty.value) e.preventDefault()
}
window.addEventListener('beforeunload', beforeUnload)
onBeforeUnmount(() => window.removeEventListener('beforeunload', beforeUnload))
onBeforeRouteLeave(() => (dirty.value && !saving.value ? confirm('You have unsaved changes. Leave this page?') : true))
</script>

<template>
  <div v-if="loading" class="muted pad">Loading…</div>
  <template v-else>
    <div class="list-head">
      <h1>{{ isEdit ? `Edit ${existing?.po_number || 'PO'}` : 'New purchase order' }}</h1>
      <router-link :to="isEdit ? `/pos/${props.id}` : '/'" class="btn ghost">Cancel</router-link>
    </div>

    <div v-if="existing?.status === 'REJECTED'" class="note warn">
      <strong>This PO was rejected.</strong> Reason:
      “{{ existing.history.filter((h) => h.action === 'REJECT').at(-1)?.remark }}”.
      Fix it below, then click <em>Save &amp; submit</em> to send it back for approval.
    </div>

    <p v-if="pageError" class="error-box" role="alert">{{ pageError }}</p>

    <form @submit.prevent="save(true)" novalidate>
      <!-- PDF -->
      <section class="card">
        <h2>1. Original PDF</h2>
        <label class="dropzone" :class="{ over: dragOver, bad: fileError }"
               @dragover.prevent="dragOver = true" @dragleave="dragOver = false" @drop.prevent="onDrop">
          <input type="file" accept="application/pdf,.pdf" hidden @change="pickFile($event.target.files[0])" />
          <span v-if="file">📎 <strong>{{ file.name }}</strong> ({{ (file.size / 1024).toFixed(0) }} KB) · click to change</span>
          <span v-else-if="existing?.has_pdf">📎 Current file: <strong>{{ existing.pdf_filename }}</strong> · click or drop to replace</span>
          <span v-else>Drop the PO PDF here, or <u>click to choose</u> (max 5 MB)</span>
        </label>
        <p v-if="fileError" class="field-error">{{ fileError }}</p>

        <div v-if="reading" class="note">⏳ Reading the PDF… A digital PDF takes a second. A scanned page needs OCR and can take up to two minutes on the free server.</div>
        <div v-else-if="extraction && extraction.readable" class="note" :class="{ warn: extraction.extraction_method === 'ocr' }">
          <strong>{{ extraction.extraction_method === 'ocr' ? '🔍 Read with OCR' : '📄 Read from the PDF' }}.</strong>
          Fields with a coloured left edge came from the PDF. Please check them against the original.
          <div v-for="w in extraction.warnings" :key="w" class="small">• {{ w }}</div>
        </div>
        <div v-else-if="extraction" class="note warn">
          <strong>⚠️ {{ extraction.message }}</strong>
          <div class="small">The PDF will still be attached and stored with the PO.</div>
        </div>
        <div v-if="file && !reading" class="small">
          <button type="button" class="btn ghost small" @click="readPdf">↻ Read this PDF again</button>
        </div>
        <p class="muted small">The original is stored safely with the PO so anyone reviewing it can open it later.
          Data entry: <strong>{{ { manual: 'typed by hand', text_layer: 'read from PDF text', ocr: 'read with OCR' }[extractionMethod] }}</strong></p>
      </section>

      <!-- Header -->
      <section class="card">
        <h2>2. PO details</h2>
        <div class="grid4">
          <label :class="{ invalid: err('po_number'), 'from-pdf': fromPdf.has('po_number') }">PO number *
            <input v-model="form.po_number" placeholder="PO-2026-001" />
            <span v-if="err('po_number')" class="field-error">{{ err('po_number') }}</span>
          </label>
          <label :class="{ invalid: err('po_date'), 'from-pdf': fromPdf.has('po_date') }">PO date *
            <input v-model="form.po_date" placeholder="DD-MM-YYYY" />
            <span v-if="err('po_date')" class="field-error">{{ err('po_date') }}</span>
          </label>
          <label class="span2" :class="{ invalid: err('vendor_name'), 'from-pdf': fromPdf.has('vendor_name') }">Vendor *
            <input v-model="form.vendor_name" placeholder="ABC Industries" />
            <span v-if="err('vendor_name')" class="field-error">{{ err('vendor_name') }}</span>
          </label>
        </div>
      </section>

      <!-- Line items -->
      <section class="card">
        <h2>3. Line items</h2>
        <div class="table-wrap">
          <table class="table lines" :class="{ 'from-pdf': fromPdf.has('lines') }">
            <thead>
              <tr><th>#</th><th>SKU</th><th>Description</th><th class="num">Qty</th>
                <th class="num">Unit price (₹)</th><th class="num">Line total (₹)</th><th></th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, i) in form.line_items" :key="i">
                <td class="muted">{{ i + 1 }}</td>
                <td><input v-model="row.sku" placeholder="MC-001" class="w-sku" /></td>
                <td :class="{ invalid: err(`line_items.${i}.description`) }">
                  <textarea v-model="row.description" rows="1" placeholder="Body Wash 200ml"></textarea>
                  <span v-if="err(`line_items.${i}.description`)" class="field-error">{{ err(`line_items.${i}.description`) }}</span>
                </td>
                <td :class="{ invalid: err(`line_items.${i}.quantity`) }">
                  <input v-model="row.quantity" inputmode="decimal" class="num w-qty" />
                  <span v-if="err(`line_items.${i}.quantity`)" class="field-error">{{ err(`line_items.${i}.quantity`) }}</span>
                </td>
                <td :class="{ invalid: err(`line_items.${i}.unit_price`) }">
                  <input v-model="row.unit_price" inputmode="decimal" class="num" />
                  <span v-if="err(`line_items.${i}.unit_price`)" class="field-error">{{ err(`line_items.${i}.unit_price`) }}</span>
                </td>
                <td :class="{ invalid: err(`line_items.${i}.line_total`) }">
                  <input v-model="row.line_total" inputmode="decimal" class="num" :placeholder="computedTotal(row)"
                         @blur="autoFillTotal(row)" />
                  <span v-if="err(`line_items.${i}.line_total`)" class="field-error">{{ err(`line_items.${i}.line_total`) }}</span>
                </td>
                <td><button type="button" class="btn ghost small" title="Remove this line" @click="removeRow(i)">✕</button></td>
              </tr>
            </tbody>
          </table>
        </div>
        <button type="button" class="btn small" @click="addRow">+ Add line</button>
        <span class="muted small"> Tip: leave “Line total” empty and it fills in as qty × unit price when you move on.</span>
      </section>

      <!-- Totals + checks -->
      <section class="card totals">
        <h2>4. Total and checks</h2>
        <div class="grid4">
          <label :class="{ invalid: err('document_total'), 'from-pdf': fromPdf.has('document_total') }">PO total printed on the PDF (₹) *
            <input v-model="form.document_total" inputmode="decimal" class="num" placeholder="1,24,500.00" />
            <span v-if="err('document_total')" class="field-error">{{ err('document_total') }}</span>
          </label>
          <div class="stat">
            <div class="muted small">Line items add up to</div>
            <div class="big">{{ inr(checks?.calculated_total) }}</div>
          </div>
          <div class="stat span2">
            <div v-if="!checks || !touched" class="muted">Checks run automatically as you type.</div>
            <div v-else-if="checks.ok" class="ok-text">✅ All checks pass. Ready to submit.</div>
            <div v-else class="bad-text">⚠️ {{ problemCount }} thing{{ problemCount === 1 ? '' : 's' }} to fix before submitting (highlighted in red).</div>
            <div v-for="w in checks?.warnings || []" :key="w" class="warn-text small">ℹ️ {{ w }}</div>
          </div>
        </div>
      </section>

      <div class="actions sticky">
        <button type="button" class="btn" :disabled="saving" @click="save(false)">Save draft</button>
        <button type="submit" class="btn primary" :disabled="saving || (touched && checks && !checks.ok)"
                :title="checks && !checks.ok ? 'Fix the highlighted fields first' : ''">
          {{ saving ? 'Saving…' : existing?.status === 'REJECTED' ? 'Save & resubmit' : 'Save & submit' }}
        </button>
      </div>
    </form>
  </template>
</template>
