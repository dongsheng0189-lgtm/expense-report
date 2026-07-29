// 資安 pane（Task 3）：目前鎖定中（解鎖/封鎖裝置）+ 資安事件（一鍵已讀）+ 推播通知開關（Task 6）。
// CSS 沿用既有 wk-* 系統（wk-card/wk-card-head/wk-table/wk-badge/wk-empty）；
// brief 原稿引用的 wk-section-title/wk-log-row/wk-muted 在 app.css 不存在，
// 改用既有等效 class：wk-card-head+wk-card-title（標題）、wk-table（列表，含手機版自動摺疊）、
// wk-badge-bad/wk-badge-neutral（未讀/已讀，比照裝置狀態徽章）、wk-empty（載入中/失敗訊息/推播提示文字）。
import { api } from './admin_api.js';
import { formatDateTimeTW } from './audit_util.js';
import { escapeHtml } from './admin_util.js';
import { parseLockKey, remainingMinutes } from './security_helpers.mjs';
import { getPushState, enablePush, disablePush } from './push_subscribe.js';

export async function renderSecurity(container, ctx = {}) {
  container.innerHTML = '<div class="wk-empty">載入中…</div>';
  let data;
  try {
    const { status, data: d } = await api.securityOverview();
    if (status !== 200 || d.status !== 'ok') throw new Error();
    data = d;
  } catch (_e) {
    container.innerHTML = '<div class="wk-empty">載入失敗</div>';
    return;
  }
  if (ctx.onCountChange) ctx.onCountChange(data.unack_count || 0);

  const now = Date.now();
  const lockRows = (data.active_locks || []).map((l) => {
    const { uid } = parseLockKey(`${l.device_uid}|${l.ip}`);
    const mins = remainingMinutes(l.locked_until, now);
    const canBlock = l.device_id != null;
    return `
      <tr data-lock="${l.id}" data-can-block="${canBlock}">
        <td data-label="裝置">${escapeHtml(uid).slice(0, 10)}…</td>
        <td data-label="IP">${escapeHtml(l.ip)}</td>
        <td data-label="鎖定狀態">鎖到 ${formatDateTimeTW(l.locked_until)}（剩 ${mins} 分・第 ${l.lock_count} 次）</td>
        <td class="wk-rowbtns">
          <button class="wk-btn wk-btn-secondary" data-act="unlock" type="button">解鎖</button>
          <button class="wk-btn wk-btn-danger-soft" data-act="block" type="button" ${canBlock ? '' : 'disabled'}>封鎖裝置</button>
        </td>
      </tr>`;
  }).join('') || '<tr><td colspan="4">目前沒有鎖定中的裝置</td></tr>';

  const evRows = (data.events || []).map((e) => `
      <tr>
        <td data-label="狀態">${e.acknowledged
          ? '<span class="wk-badge wk-badge-neutral">已讀</span>'
          : '<span class="wk-badge wk-badge-bad">未讀</span>'}</td>
        <td data-label="時間">${formatDateTimeTW(e.created_at)}</td>
        <td data-label="內容">${escapeHtml(e.detail || '')}</td>
      </tr>`).join('') || '<tr><td colspan="3">尚無資安事件</td></tr>';

  container.innerHTML = `
    <div class="wk-card">
      <div class="wk-card-head"><span class="wk-card-title">目前鎖定中</span></div>
      <div class="table-wrap"><table class="wk-table">
        <thead><tr><th>裝置</th><th>IP</th><th>鎖定狀態</th><th>操作</th></tr></thead>
        <tbody id="sec-locks">${lockRows}</tbody>
      </table></div>
    </div>
    <div class="wk-card" style="margin-top:12px">
      <div class="wk-card-head"><span class="wk-card-title">資安事件</span><span class="wk-spacer"></span>
        <button class="wk-btn wk-btn-secondary wk-btn-sm" id="sec-ack" type="button">全部標為已讀</button>
      </div>
      <div class="table-wrap"><table class="wk-table">
        <thead><tr><th>狀態</th><th>時間</th><th>內容</th></tr></thead>
        <tbody id="sec-events">${evRows}</tbody>
      </table></div>
    </div>
    <div class="wk-card" style="margin-top:12px">
      <div class="wk-card-head"><span class="wk-card-title">推播通知</span><span class="wk-spacer"></span>
        <button class="wk-btn wk-btn-secondary wk-btn-sm" id="sec-push-toggle" type="button" disabled>—</button>
      </div>
      <div class="wk-empty" id="sec-push-hint">檢查中…</div>
    </div>
    <div class="wk-empty" style="margin-top:12px;text-align:center;color:#9aa0a6;font-size:12px">系統版本 · ${escapeHtml(data.version || '----')}</div>`;

  container.querySelector('#sec-ack')?.addEventListener('click', async () => {
    await api.securityAck();
    if (ctx.onCountChange) ctx.onCountChange(0);
    renderSecurity(container, ctx);
  });
  container.querySelectorAll('tr[data-lock]').forEach((row) => {
    const id = row.dataset.lock;
    row.querySelector('[data-act="unlock"]').addEventListener('click', async () => {
      if (!confirm('確定解鎖？該裝置將可立即再登入。')) return;
      const { status, data } = await api.securityUnlock(id);
      if (status !== 200 || (data && data.status !== 'ok')) {
        if (data && data.message) alert(data.message);
      }
      renderSecurity(container, ctx);
    });
    const blockBtn = row.querySelector('[data-act="block"]');
    if (blockBtn && !blockBtn.disabled) {
      blockBtn.addEventListener('click', async () => {
        if (!confirm('確定封鎖此裝置？該機需重新綁定核准才能再用。')) return;
        const { data: d } = await api.securityBlockDevice(id);
        if (d && d.status !== 'ok' && d.message) alert(d.message);
        renderSecurity(container, ctx);
      });
    }
  });

  const pushBtn = container.querySelector('#sec-push-toggle');
  const pushHint = container.querySelector('#sec-push-hint');
  async function refreshPush() {
    const st = await getPushState();
    if (!st.supported) {
      pushBtn.textContent = '不支援'; pushBtn.disabled = true;
      pushHint.textContent = '此裝置/瀏覽器不支援推播（iOS 需先「加到主畫面」）。';
      return;
    }
    if (st.permission === 'denied') {
      pushBtn.textContent = '已封鎖'; pushBtn.disabled = true;
      pushHint.textContent = '通知權限已被封鎖，請到瀏覽器設定開啟。';
      return;
    }
    pushBtn.disabled = false;
    pushBtn.textContent = st.subscribed ? '關閉推播' : '開啟推播';
    pushHint.textContent = st.subscribed ? '鎖定事件會推播到此裝置。' : '開啟後鎖定事件會推播到此裝置。';
    pushBtn.dataset.on = st.subscribed ? '1' : '0';
  }
  pushBtn?.addEventListener('click', async () => {
    pushBtn.disabled = true;
    try {
      if (pushBtn.dataset.on === '1') {
        await disablePush(api);
      } else {
        const r = await enablePush(api);
        if (!r.ok) {
          if (r.reason === 'denied') alert('未取得通知權限。');
          else if (r.reason === 'disabled') alert('伺服器尚未設定推播（VAPID）。');
        }
      }
    } catch (e) {
      alert('推播設定失敗。');
    }
    await refreshPush();
  });
  refreshPush();
}
