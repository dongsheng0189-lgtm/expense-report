import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatMoney, formatDateTimeTW } from '../../app/static/js/audit_util.js';

test('formatMoney 遮罩後千分位', () => {
  assert.equal(formatMoney(1290), '129.0');
  assert.equal(formatMoney(0), '0.0');
  assert.equal(formatMoney(1805), '180.5');
  assert.equal(formatMoney(null), '0.0');   // 沿用舊語意：非數字視為 0，小計欄不顯示破折號
});

test('formatDateTimeTW Asia/Taipei', () => {
  // 2026-07-08T06:23:00Z = 台灣 14:23
  assert.equal(formatDateTimeTW('2026-07-08T06:23:00Z'), '07/08 14:23');
});
test('formatDateTimeTW null/空', () => {
  assert.equal(formatDateTimeTW(null), '—');
  assert.equal(formatDateTimeTW(''), '—');
});
