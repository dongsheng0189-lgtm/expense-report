import { reportIfReauthRequired } from './reauth_lock.js';
import { reportIfSessionExpired } from './session_guard.js';
import { reportIfDeviceRevoked } from './device_gate.js';

async function j(url, opts) {
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  reportIfReauthRequired(r.status, data);
  reportIfSessionExpired(r.status, data);
  reportIfDeviceRevoked(r.status, data);
  return { status: r.status, data };
}

export const periodsApi = {
  // 所有會計期間清單（新到舊），供核銷頁月份切換下拉 + 月報表選期用
  list: () => j('/periods/'),
  getSettings: () => j('/periods/settings'),
  patchSettings: (body) => j('/periods/settings', {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }),
  // 農曆年提早結期（會計）：改某期 end_date
  patchEndDate: (pid, endDate) => j(`/periods/${pid}/end-date`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ end_date: endDate }),
  }),
};
