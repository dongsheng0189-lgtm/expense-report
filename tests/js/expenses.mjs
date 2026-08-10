import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  formatAmount, lightLabel, businessDateDisplay, parseAmountInput, categoryOptionsHtml, sumAmounts,
} from '../../app/static/js/expenses_util.js';

test('formatAmount thousands + null', () => {
  assert.equal(formatAmount(1290), '1,290');
  assert.equal(formatAmount(5230.5), '5,230.5');
  assert.equal(formatAmount(null), '—');
});

test('sumAmounts 分為單位加總、避免浮點誤差、忽略非數值', () => {
  assert.equal(sumAmounts([{ amount: 1290 }, { amount: 50 }, { amount: 999.5 }]), 2339.5);
  assert.equal(sumAmounts([{ amount: 0.1 }, { amount: 0.2 }]), 0.3);        // 非 0.30000000000000004
  assert.equal(sumAmounts([{ amount: 100 }, { amount: null }, {}]), 100);   // null/缺欄忽略
  assert.equal(sumAmounts([]), 0);
  assert.equal(sumAmounts(null), 0);
});

test('lightLabel maps', () => {
  assert.equal(lightLabel('green'), '🟢');
  assert.equal(lightLabel('yellow'), '🟡');
  assert.equal(lightLabel('red'), '🔴');
});

test('parseAmountInput strips commas / currency / blanks', () => {
  assert.deepEqual(parseAmountInput('1,200'), { value: 1200, valid: true });
  assert.deepEqual(parseAmountInput('1200'), { value: 1200, valid: true });
  assert.deepEqual(parseAmountInput('NT$ 5,230'), { value: 5230, valid: true });
  assert.deepEqual(parseAmountInput(''), { value: null, valid: false });
  assert.deepEqual(parseAmountInput('abc'), { value: null, valid: false });
});

test('businessDateDisplay taiwan', () => {
  // 台灣 07:59 的 UTC = 2026-07-06T23:59Z → 顯示日期 2026-07-07（此函式只做格式化日期，不做 08:00 分界）
  assert.equal(businessDateDisplay('2026-07-06T23:59:00+00:00'), '2026-07-07');
});

// 2026-08-07 起後端 /expenses/categories 回傳扁平清單（已排序、已過濾隱藏項），
// 前端不再分組——原本的 optgroup 與「無子類大類」特例都拿掉了。
test('categoryOptionsHtml 扁平渲染、無 optgroup、selected + 未分類', () => {
  const list = [{ id: 9, name: '特支' }, { id: 4, name: '雜項支出' }, { id: 3, name: '誤差' }];
  const html = categoryOptionsHtml(list, 4);
  assert.doesNotMatch(html, /optgroup/);
  assert.ok(html.startsWith('<option value="">未分類</option>'));
  assert.ok(html.includes('<option value="9">特支</option>'));
  assert.ok(html.includes('<option value="4" selected>雜項支出</option>'));
  assert.ok(html.includes('<option value="3">誤差</option>'));
});

test('categoryOptionsHtml 保持後端給的順序', () => {
  const html = categoryOptionsHtml([{ id: 1, name: '特支' }, { id: 2, name: '雜項支出' }], null);
  assert.ok(html.indexOf('特支') < html.indexOf('雜項支出'));
});

test('categoryOptionsHtml 空清單仍有 未分類', () => {
  const html = categoryOptionsHtml([], null);
  assert.ok(html.includes('<option value="">未分類</option>'));
  assert.doesNotMatch(html, /optgroup/);
  assert.equal(categoryOptionsHtml(null, null), '<option value="">未分類</option>');
});

test('categoryOptionsHtml 分類名稱有 escape', () => {
  const html = categoryOptionsHtml([{ id: 1, name: '<b>擋退招/補客</b>' }], null);
  assert.ok(html.includes('&lt;b&gt;擋退招/補客&lt;/b&gt;'));
});
