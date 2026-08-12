import { test } from 'node:test';
import assert from 'node:assert/strict';
import { withBusy } from '../../app/static/js/ui_busy.js';

// Bug（2026-08-12 真機驗收）：員工「無單據建帳」按送出後沒有任何反應（4G 一次往返 400ms 以上、
// 觀測到 /auth/verify 就要 1199ms），使用者以為沒按到就再按 → 同一筆單被建了四次。
// 丟棄同理：連點兩下，第二個 DELETE 會拿到 404 → 畫面顯示「丟棄失敗」但單其實已經刪掉了。
// 這支鎖住共用的送出中狀態：進行中 disable（第二次點擊直接不執行）＋文字提示，結束一定復原。

function fakeBtn(label = '送出') {
  return { disabled: false, textContent: label };
}

test('withBusy：執行中按鈕 disabled 且文字換成 busyText', async () => {
  const btn = fakeBtn();
  let seen = null;
  await withBusy(btn, async () => { seen = { disabled: btn.disabled, text: btn.textContent }; }, '送出中…');
  assert.deepEqual(seen, { disabled: true, text: '送出中…' });
});

test('withBusy：結束後還原 disabled 與原文字', async () => {
  const btn = fakeBtn('建立');
  await withBusy(btn, async () => {}, '送出中…');
  assert.equal(btn.disabled, false);
  assert.equal(btn.textContent, '建立');
});

test('withBusy：進行中再點一次不會重複執行（防連點＝不會重複建單）', async () => {
  const btn = fakeBtn();
  let calls = 0;
  let release;
  const gate = new Promise((r) => { release = r; });
  const first = withBusy(btn, async () => { calls += 1; await gate; }, '送出中…');
  const second = withBusy(btn, async () => { calls += 1; }, '送出中…');
  await second;
  assert.equal(calls, 1);
  release();
  await first;
  assert.equal(calls, 1);
});

test('withBusy：fn 拋錯也要還原按鈕（不會卡在送出中）', async () => {
  const btn = fakeBtn();
  await assert.rejects(withBusy(btn, async () => { throw new Error('boom'); }, '送出中…'));
  assert.equal(btn.disabled, false);
  assert.equal(btn.textContent, '送出');
});

test('withBusy：沒給 busyText 就只 disable、不動文字', async () => {
  const btn = fakeBtn('↻');
  await withBusy(btn, async () => { assert.equal(btn.textContent, '↻'); });
  assert.equal(btn.disabled, false);
});

test('withBusy：回傳 fn 的結果', async () => {
  const btn = fakeBtn();
  const r = await withBusy(btn, async () => ({ status: 200 }), '送出中…');
  assert.deepEqual(r, { status: 200 });
});
