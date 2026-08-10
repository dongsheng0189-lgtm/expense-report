import test from 'node:test';
import assert from 'node:assert';
import { todayTW, buildManualEntryPayload, manualEntryErrMsg } from '../../app/static/js/audit_util.js';

test('todayTW 用台灣時區換算，不是裸 UTC——UTC 20:00 在台灣已經跨到隔天', () => {
  // 2026-08-09T20:00:00Z + 8 小時 = 台灣 2026-08-10 04:00，應回傳 2026-08-10，
  // 若誤用 d.toISOString().slice(0,10) 會錯算成 2026-08-09（鐵律：時間 UI 一律台灣時間）。
  assert.equal(todayTW(new Date('2026-08-09T20:00:00Z')), '2026-08-10');
});

test('todayTW 不帶參數時回傳合法的 YYYY-MM-DD 格式（用現在時刻）', () => {
  assert.match(todayTW(), /^\d{4}-\d{2}-\d{2}$/);
});

test('無單據建帳：帳務日必填', () => {
  const r = buildManualEntryPayload({ businessDate: '', amount: '100' });
  assert.equal(r.ok, false);
  assert.equal(r.error, '請選擇帳務日');
});

test('無單據建帳：金額必填且格式要合法（沿用 parseAmountInput 規則）', () => {
  const r1 = buildManualEntryPayload({ businessDate: '2026-08-10', amount: '' });
  assert.equal(r1.ok, false);
  assert.equal(r1.error, '金額格式不正確');
  const r2 = buildManualEntryPayload({ businessDate: '2026-08-10', amount: 'abc' });
  assert.equal(r2.ok, false);
  assert.equal(r2.error, '金額格式不正確');
});

test('無單據建帳：金額支援千分位逗號/$ 前綴（parseAmountInput 既有行為）', () => {
  const r = buildManualEntryPayload({ businessDate: '2026-08-10', amount: 'NT$1,250' });
  assert.equal(r.ok, true);
  assert.equal(r.body.amount, 1250);
});

test('無單據建帳：必填都到位時組出後端要的 body，選填欄位 trim 後帶出去', () => {
  const r = buildManualEntryPayload({
    businessDate: '2026-08-10', amount: '350', summary: '  計程車費  ',
    categoryId: '5', reason: ' 沒收據 ', note: '  ',
  });
  assert.deepEqual(r, {
    ok: true,
    body: {
      business_date: '2026-08-10', amount: 350, summary: '計程車費',
      category_id: 5, reason: '沒收據', note: '',
    },
  });
});

test('無單據建帳：分類留空或未選一律送 null（未分類）', () => {
  const r1 = buildManualEntryPayload({ businessDate: '2026-08-10', amount: '100', categoryId: '' });
  assert.equal(r1.body.category_id, null);
  const r2 = buildManualEntryPayload({ businessDate: '2026-08-10', amount: '100' });
  assert.equal(r2.body.category_id, null);
});

test('封月被擋（400）要照後端中文原文顯示，不能蓋成通用訊息', () => {
  assert.equal(
    manualEntryErrMsg(400, { message: '該期間已封月，請改歸到其他日期' }, '新增失敗，請重試'),
    '該期間已封月，請改歸到其他日期',
  );
});

test('其餘 400 英文錯誤碼查表轉成中文', () => {
  assert.equal(manualEntryErrMsg(400, { message: 'business_date required' }, 'x'), '請選擇帳務日');
  assert.equal(manualEntryErrMsg(400, { message: 'amount_zero' }, 'x'), '金額不可為 0');
  assert.equal(manualEntryErrMsg(400, { message: 'note_too_long' }, 'x'), '備註不可超過 200 字');
});

test('未來帳務日被後端擋下時要有中文訊息，不能把英文錯誤碼直接丟給使用者看', () => {
  assert.equal(
    manualEntryErrMsg(400, { message: 'business_date_future' }, '新增失敗，請重試'),
    '帳務日不能選未來日期',
  );
});

test('403/401 用 error 鍵不是 message，這裡查不到就回退呼叫端的預設訊息', () => {
  assert.equal(manualEntryErrMsg(403, { error: 'forbidden' }, '新增失敗，請重試'), '新增失敗，請重試');
  assert.equal(manualEntryErrMsg(401, { error: 'unauthenticated' }, '新增失敗，請重試'), '新增失敗，請重試');
});

test('其他狀態碼或缺漏 data 一律回退預設訊息，不能炸', () => {
  assert.equal(manualEntryErrMsg(500, {}, '新增失敗，請重試'), '新增失敗，請重試');
  assert.equal(manualEntryErrMsg(400, undefined, '新增失敗，請重試'), '新增失敗，請重試');
  assert.equal(manualEntryErrMsg(400, null, '新增失敗，請重試'), '新增失敗，請重試');
});
