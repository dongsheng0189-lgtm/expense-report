import { test } from 'node:test';
import assert from 'node:assert';
import { badgeFor, badgeClassFor } from '../../app/static/js/learning_pane.js';

test('釘選群組回「釘選」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: true, count: 0 }] }), '釘選');
});

test('高信心（count≥3 唯一領先、非釘選）回「高信心」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: false, count: 4 }, { category_id: 6, pinned: false, count: 1 }] }), '高信心');
});

test('無權威（chosen 為 null）回「學習中」', () => {
  assert.strictEqual(badgeFor({ chosen_category_id: null, rows: [{ category_id: 5, pinned: false, count: 2 }] }), '學習中');
});

test('badgeClassFor：釘選群組回 wk-badge-scope', () => {
  assert.strictEqual(badgeClassFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: true, count: 0 }] }), 'wk-badge-scope');
});

test('badgeClassFor：高信心回 wk-badge-done', () => {
  assert.strictEqual(badgeClassFor({ chosen_category_id: 5, rows: [{ category_id: 5, pinned: false, count: 4 }, { category_id: 6, pinned: false, count: 1 }] }), 'wk-badge-done');
});

test('badgeClassFor：學習中回 wk-badge-neutral', () => {
  assert.strictEqual(badgeClassFor({ chosen_category_id: null, rows: [{ category_id: 5, pinned: false, count: 2 }] }), 'wk-badge-neutral');
});
