import { test } from 'node:test';
import assert from 'node:assert/strict';
import { paginate, PAGE_SIZE } from '../../app/static/js/paginate.js';

const range = (n) => Array.from({ length: n }, (_, i) => i + 1);

test('每頁 20、頁數計算', () => {
  assert.equal(PAGE_SIZE, 20);
  assert.equal(paginate(range(45), 1).totalPages, 3);   // 45 → 3 頁
  assert.equal(paginate(range(40), 1).totalPages, 2);   // 剛好整除
  assert.equal(paginate(range(20), 1).totalPages, 1);
});

test('第 1 頁取前 20、第 3 頁取尾 5', () => {
  const p1 = paginate(range(45), 1);
  assert.equal(p1.items.length, 20);
  assert.deepEqual([p1.items[0], p1.items[19]], [1, 20]);
  const p3 = paginate(range(45), 3);
  assert.equal(p3.items.length, 5);
  assert.deepEqual([p3.items[0], p3.items[4]], [41, 45]);
});

test('頁碼超界夾回範圍', () => {
  assert.equal(paginate(range(45), 99).page, 3);   // 太大 → 末頁
  assert.equal(paginate(range(45), 0).page, 1);    // 太小 → 第 1 頁
  assert.equal(paginate(range(45), -5).page, 1);
});

test('空清單視為 1 頁 0 筆', () => {
  const r = paginate([], 1);
  assert.equal(r.totalPages, 1);
  assert.equal(r.total, 0);
  assert.deepEqual(r.items, []);
  assert.equal(paginate(null, 1).total, 0);
});
