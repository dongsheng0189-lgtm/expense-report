// 手機殼共用小工具（員工/主管手機殼共用）。原定義於 employee_app.js，抽出去重。
import { reportIfLocationBlocked } from './location_block.js';
import { reportIfReauthRequired } from './reauth_lock.js';
import { reportIfSessionExpired } from './session_guard.js';
import { reportIfDeviceRevoked } from './device_gate.js';
import { nextScale, scaleLabel, applyScale, readScale, saveScale } from './font_scale.js';

let toastTimer = null;
export function mbToast(msg) {
  const el = document.getElementById('mb-toast');
  if (!el) return;
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}

// 頂列「字」icon：點一下循環 預設→中→大→預設，設定跟裝置走（localStorage）。
// 三個手機殼（員工/主管/經理）共用同一份，避免三處各寫一遍走鐘。
// 首次繪製前的套用在 base.html 的 <head> inline script，這裡只管點擊後的切換。
export function wireFontScale() {
  const btn = document.getElementById('mb-fontsize');
  if (!btn) return;
  btn.addEventListener('click', () => {
    const s = nextScale(readScale());
    saveScale(s);
    applyScale(document.documentElement, s);
    mbToast(`字級：${scaleLabel(s)}`);
  });
}

// 切走 pane 前停止該 pane 容器內任何 live 相機串流（影像不落地）。
export function stopPaneCamera(container) {
  if (!container) return;
  container.querySelectorAll('video').forEach((v) => {
    if (v.srcObject) {
      v.srcObject.getTracks().forEach((t) => t.stop());
      v.srcObject = null;
    }
  });
}

export async function postJSON(url, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json().catch(() => ({}));
  reportIfLocationBlocked(res.status, data);
  reportIfReauthRequired(res.status, data);
  reportIfSessionExpired(res.status, data);
  reportIfDeviceRevoked(res.status, data);
  return { status: res.status, data };
}
