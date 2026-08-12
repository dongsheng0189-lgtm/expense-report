import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as report from '../../app/static/js/report_entry.js';

// shell（計算機）與 report（報帳）拆成兩包後，兩者之間只剩這兩個函式。
// 沒有這支測試，改名或漏匯出會讓線上「按 = 沒反應」而所有測試照樣綠。

test('report_entry 匯出 shell 需要的兩個入口', () => {
  assert.equal(typeof report.openAuth, 'function');
  assert.equal(typeof report.openAuthTotp, 'function');
});

test('report_entry 不多匯出別的東西（介面要小才鎖得住）', () => {
  assert.deepEqual(Object.keys(report).sort(), ['openAuth', 'openAuthTotp']);
});
