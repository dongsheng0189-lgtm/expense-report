import { escapeHtml } from './admin_util.js';

export function formatMoney(n) {
  const num = Number(n) || 0;
  return num.toLocaleString('en-US');
}

export function formatDateTimeTW(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Taipei', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(d);
  const g = (t) => (parts.find((x) => x.type === t) || {}).value;
  return `${g('month')}/${g('day')} ${g('hour')}:${g('minute')}`;
}

const ACTION_LABELS = {
  edit: '修改',
  check: '簽核',
  reconcile: '核銷',
  reject: '退回',
  move_period: '挪期',
  void: '作廢',
};

export function action_label(action) {
  return ACTION_LABELS[action] || action || '';
}

const STATUS_LABELS = {
  submitted: '待稽核',
  audited: '已稽核',
  reconciled: '已核銷',
  rejected: '會計退回',
};

export function status_label(status) {
  return STATUS_LABELS[status] || status || '';
}

// 操作記錄的 A→B 明細。匯出供 admin_logs.js（經理端操作記錄）共用——
// 同一份操作記錄在主管端與經理端不該長不一樣。
export function fmtVal(v) {
  return (v === null || v === undefined || v === '') ? '（空）' : String(v);
}

export function renderTrailRows(logs) {
  if (!logs || !logs.length) return '<div class="au-trail-empty">無修改記錄</div>';
  return logs.map((l) => {
    const detail = (l.changes || [])
      .map((c) => `${escapeHtml(c.field)} ${escapeHtml(fmtVal(c.from))}→${escapeHtml(fmtVal(c.to))}`)
      .join('；');
    const suffix = detail ? `：${detail}` : '';
    // 退回的軌跡後端刻意不給 actor_name（不顯示是哪個會計退的）。
    // 這時整個「姓名・」前綴都不渲染，否則會變成難看的「—・時間・退回」。
    const who = l.actor_name ? `${escapeHtml(l.actor_name)}・` : '';
    return `<div class="au-trail-row">${who}${formatDateTimeTW(l.ts)}・${action_label(l.action)}${suffix}</div>`;
  }).join('');
}

// 後端明確講原因的 409 要照實顯示。原本一律回退到「金額/分類/備註儲存失敗」，
// 主管看到會以為是網路或格式問題，實際上是該單所屬期間已封月——改不動也打不了勾，
// 重試幾次都沒用（打勾鈕會先送 /audit/<id> 存欄位，那步就被封月閘擋掉了）。
const AUDIT_ERR_MSGS = {
  period_closed: '此單所屬期間已封月，不能修改或打勾',
  'not editable': '此單目前狀態不能修改',
  'not checkable': '此單目前狀態不能打勾',
};

export function auditErrMsg(status, data, fallback) {
  if (status === 409) {
    const msg = AUDIT_ERR_MSGS[data && data.message];
    if (msg) return msg;
  }
  return fallback;
}

// 主管總表的「🔄 已重新確認」標記顯示條件：被會計退回過又被主管重新打勾（resubmitted_at 有值）。
// 目前又是 rejected 就不顯示——那代表它又被退回了，總表另有退回標示，再說「已重新確認」會誤導。
// 核銷後仍顯示：主管回顧那一班時，「這張曾被退回並處理好」仍是有效事實。
// （會計端另有一套 gate 在 status==='audited'，見 reconcile.js showResubmitBadge，兩者刻意不同。）
export function showResubmitTag(item) {
  return !!(item && item.resubmitted_at) && item.status !== 'rejected';
}
