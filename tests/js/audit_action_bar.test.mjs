import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isCurrentBusinessDay, shouldShowActionBar } from '../../app/static/js/manager_audit_mobile.js';

// 2026-08-12 使用者兩次裁決：
//  ① 先要求「總表查詢一律不要有交班/結班」
//  ② 實測後改成「總表查詢**當前這一班**要留著」——因為打勾後會跳到總表查詢核對，
//     看完在那裡按交班/結班才順手；只有翻到**過去**的營業日才不該出現。
// ⚠️「當前」不等於「今天」：總表的日期分組跟著結班走，最後一次結班在 12 號時，
//   當前未結班那批的標籤就是 12 號，即使系統日期已經是 13 號。
//   business-days 清單是新到舊，所以 dates[0] 就是當前那一班的日子。

test('isCurrentBusinessDay：選到清單最新那天＝當前這一班', () => {
  assert.equal(isCurrentBusinessDay('2026-08-12', ['2026-08-12', '2026-08-11']), true);
});

test('isCurrentBusinessDay：選到過去的營業日＝不是當前', () => {
  assert.equal(isCurrentBusinessDay('2026-08-11', ['2026-08-12', '2026-08-11']), false);
});

test('isCurrentBusinessDay：清單是空的（史上沒單）就不當成當前，寧可不顯示', () => {
  assert.equal(isCurrentBusinessDay('2026-08-12', []), false);
  assert.equal(isCurrentBusinessDay('', ['2026-08-12']), false);
});

test('shouldShowActionBar：待稽核一律顯示', () => {
  assert.equal(shouldShowActionBar({ sub: 'pending', summaryIsCurrent: false }), true);
});

test('shouldShowActionBar：總表查詢看當前那一班 → 顯示', () => {
  assert.equal(shouldShowActionBar({ sub: 'summary', summaryIsCurrent: true }), true);
});

test('shouldShowActionBar：總表查詢翻到過去的營業日 → 隱藏', () => {
  assert.equal(shouldShowActionBar({ sub: 'summary', summaryIsCurrent: false }), false);
});
