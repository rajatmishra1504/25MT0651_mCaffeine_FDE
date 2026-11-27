// Display helpers. The server stores ISO dates and paise; we only change how they LOOK.

// '2026-11-15' -> '15-11-2026'
export function showDate(iso) {
  if (!iso) return '—'
  const [y, m, d] = iso.slice(0, 10).split('-')
  return `${d}-${m}-${y}`
}

// '124500.00' -> '₹1,24,500.00' (Indian grouping). Uses the string, not a float,
// so big amounts never lose paise.
export function inr(amount) {
  if (amount === null || amount === undefined || amount === '') return '—'
  const s = String(amount)
  const neg = s.startsWith('-')
  const [rupees, paise = '00'] = s.replace('-', '').split('.')
  let r = rupees
  if (r.length > 3) {
    let head = r.slice(0, -3)
    const tail = r.slice(-3)
    head = head.replace(/\B(?=(\d{2})+(?!\d))/g, ',')
    r = `${head},${tail}`
  }
  return `${neg ? '-' : ''}₹${r}.${paise.padEnd(2, '0').slice(0, 2)}`
}

// Server timestamps are UTC; show them in Indian time.
export function showDateTime(iso) {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  }) + ' IST'
}

export const STATUS_HELP = {
  DRAFT: 'Only you can see it. Edit freely, then submit.',
  SUBMITTED: 'Waiting for a Finance approver. Locked for editing.',
  APPROVED: 'Approved. This is final.',
  REJECTED: 'Sent back. Fix it and submit again.',
}

export const ACTION_LABEL = {
  CREATE: 'Created', EDIT: 'Edited', SUBMIT: 'Submitted', RESUBMIT: 'Resubmitted',
  APPROVE: 'Approved', REJECT: 'Rejected',
}
