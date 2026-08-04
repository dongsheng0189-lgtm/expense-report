import { reportIfReauthRequired } from './reauth_lock.js';
import { reportIfSessionExpired } from './session_guard.js';
import { reportIfDeviceRevoked } from './device_gate.js';

async function j(url, opts) {
  const r = await fetch(url, opts);
  let data = {};
  try { data = await r.json(); } catch (e) { /* 非 JSON：留空物件 */ }
  reportIfReauthRequired(r.status, data);
  reportIfSessionExpired(r.status, data);
  reportIfDeviceRevoked(r.status, data);
  return { status: r.status, data };
}

export const rcApi = {
  pending: (q) => j('/reconcile/pending' + (q && Object.keys(q).length ? '?' + new URLSearchParams(q) : '')),
  approve: (id) => j(`/reconcile/${id}/approve`, { method: 'POST' }),
  approveBatch: (ids) => j('/reconcile/approve-batch', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  }),
  reject: (id, reason) => j(`/reconcile/${id}/reject`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reason }),
  }),
  edit: (id, patch) => j(`/reconcile/${id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  }),
  manual: (payload) => j('/reconcile/manual', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  }),
  // 注意：不是 /admin/stores —— 那支是 manager/super_admin 專用，會計會 403。
  stores: () => j('/reconcile/stores'),
  categories: () => j('/expenses/categories'),
  moveNext: (id) => j(`/reconcile/${id}/move-next`, { method: 'POST' }),
  closePreview: (pid) => j(`/reconcile/period/${pid}/close-preview`),
  closePeriod: (pid) => j(`/reconcile/period/${pid}/close`, { method: 'POST' }),
  unprocessed: () => j('/reconcile/unprocessed'),
  learningList: () => j('/reconcile/learning'),
  learningPin: (p) => j('/reconcile/learning/pin', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningUnpin: (p) => j('/reconcile/learning/unpin', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningDeleteRow: (p) => j('/reconcile/learning/row', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
  learningDeleteKeyword: (p) => j('/reconcile/learning/keyword', { method: 'DELETE', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(p) }),
};
