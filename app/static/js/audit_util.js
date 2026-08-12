import { escapeHtml } from './admin_util.js';
import { parseAmountInput } from './expenses_util.js';
import { withBusy } from './ui_busy.js';

export function formatMoney(n) {
  const num = Number(n) || 0;
  return num.toLocaleString('en-US');
}

// 台灣今天（YYYY-MM-DD）。吃 Date 供測試注入固定時刻；不帶參數就是「現在」。
// 鐵律「時間 UI 一律台灣時間」——不能用 d.toISOString().slice(0,10)，那是 UTC，
// 台灣早上 8 點前算出來的日期會少一天。
export function todayTW(d = new Date()) {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(d); // en-CA 產出 2026-07-09 格式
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

// 主管「無單據建帳」表單（Task 6）→ POST /audit/manual-entry 的 body。純函式做組裝＋必填檢查，
// 桌面 admin_audit.js／手機 manager_audit_mobile.js 共用同一份，不會兩邊必填規則慢慢兜不起來。
// fields: { businessDate, amount, summary, categoryId, reason, note }（表單原始字串/值）
// 回 { ok:true, body } 或 { ok:false, error }（error 已是可直接顯示的中文，呼叫端不用再查表）
export function buildManualEntryPayload(fields) {
  const businessDate = (fields.businessDate || '').trim();
  if (!businessDate) return { ok: false, error: '請選擇帳務日' };
  const parsed = parseAmountInput(fields.amount);
  if (!parsed.valid) return { ok: false, error: '金額格式不正確' };
  const categoryId = (fields.categoryId === '' || fields.categoryId == null) ? null : Number(fields.categoryId);
  return {
    ok: true,
    body: {
      business_date: businessDate,
      amount: parsed.value,
      summary: (fields.summary || '').trim(),
      category_id: categoryId,
      reason: (fields.reason || '').trim(),
      note: (fields.note || '').trim(),
    },
  };
}

// /audit/manual-entry 的錯誤回應跟既有 auditErrMsg 服務的端點語意不同，所以另立一份對照表
// （沒有動 auditErrMsg 本身：它的 409-only 行為已被 audit_err_msg.test.mjs 鎖住，且是給
// /audit/<id> 編輯／打勾用，兩邊 400 語意本來就不一樣，硬併會混淆兩種不相干的錯誤來源）：
// 封月被擋時後端直接回可顯示的中文原文（「該期間已封月，請改歸到其他日期」），不在下表裡的
// 400 訊息一律照原文顯示，不能蓋成通用「新增失敗」；其餘（business_date required 等）是英文
// 欄位驗證代碼，查表轉成中文。401 用全域 session_guard 攔截、403 這裡沒有專屬文案，一律回退
// 呼叫端給的 fallback。
const MANUAL_ENTRY_ERR_MSGS = {
  'business_date required': '請選擇帳務日',
  // 後端才是未來日期的真守門（input 的 max 只管 UI），所以這條錯誤碼一定要有中文對照
  business_date_future: '帳務日不能選未來日期',
  'store_id required': '店別未設定，請重新整理再試',
  'amount required': '請輸入金額',
  amount_invalid: '金額格式不正確',
  amount_zero: '金額不可為 0',
  summary_invalid: '摘要格式不正確',
  note_too_long: '備註不可超過 200 字',
};

export function manualEntryErrMsg(status, data, fallback) {
  const msg = data && data.message;
  if (status === 400 && msg) return MANUAL_ENTRY_ERR_MSGS[msg] || msg;
  return fallback;
}

// 無單據建帳表單的「取消／送出」接線（code review 修正，Task 6）：桌面 admin_audit.js
// 與手機 manager_audit_mobile.js 的 wireManualEntry 裡，取消鈕收合、送出鈕讀六欄位→組
// payload→打 API→200 判斷→錯誤訊息→try/catch 通用文案，這段控制流程逐字重複，兩邊只有
// 「查到的欄位元素長怎樣」（id 前綴不同）跟「送出成功後怎麼重載清單」（reload 參數個數不同）
// 有差，所以把「已經 querySelector 好的元素」與「reload callback」當參數傳進來，控制流程
// 只寫這一份——之後要改送出後行為或加防連點，改一處就好，不會有兩邊漏改的問題。
// 開合鈕本身（au-manual-open/mb-au-manual-open 那顆按鈕的開合切換）不在這支管，因為兩邊
// 的開合按鈕/容器 id 本來就各自獨立宣告，硬併只會多繞一層。
// box：已塞入 manualEntryFormHtml() 的表單容器（cancel 時要清空它)；
// fields：{ businessDate, amount, summary, categoryId, reason, note } 六個 input/select 元素；
// api：呼叫端的 admin_api.js api 物件；onDone：送出成功（200）後呼叫，通常是收尾重載清單。
export function wireManualEntrySubmit({ box, fields, submitBtn, cancelBtn, errEl, api, onDone }) {
  cancelBtn.addEventListener('click', () => { box.innerHTML = ''; box.dataset.open = ''; });
  // withBusy＝防連點：慢網路下按鈕原本毫無反應，使用者再按一次就會多建一筆單
  submitBtn.addEventListener('click', () => withBusy(submitBtn, async () => {
    errEl.textContent = '';
    const result = buildManualEntryPayload({
      businessDate: fields.businessDate.value,
      amount: fields.amount.value,
      summary: fields.summary.value,
      categoryId: fields.categoryId.value,
      reason: fields.reason.value,
      note: fields.note.value,
    });
    if (!result.ok) { errEl.textContent = result.error; return; }
    try {
      const { status, data } = await api.managerManualEntry(result.body);
      if (status === 200) {
        await onDone();
      } else {
        errEl.textContent = manualEntryErrMsg(status, data, '新增失敗，請重試');
      }
    } catch { errEl.textContent = '新增失敗：連線異常，請確認網路後再試'; }
  }, '送出中…'));
}
