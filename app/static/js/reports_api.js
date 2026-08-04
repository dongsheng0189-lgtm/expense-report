import { reportIfReauthRequired } from './reauth_lock.js';
import { reportIfSessionExpired } from './session_guard.js';
import { reportIfDeviceRevoked } from './device_gate.js';

async function j(url) {
  const r = await fetch(url);
  const data = await r.json().catch(() => ({}));
  reportIfReauthRequired(r.status, data);
  reportIfSessionExpired(r.status, data);
  reportIfDeviceRevoked(r.status, data);
  return { status: r.status, data };
}

export const reportsApi = {
  monthly: (periodId) => j(`/reports/monthly${periodId ? `?period_id=${periodId}` : ''}`),
};
