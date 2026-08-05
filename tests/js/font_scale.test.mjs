import test from 'node:test';
import assert from 'node:assert';
import {
  SCALES, nextScale, scaleLabel, applyScale,
} from '../../app/static/js/font_scale.js';

test('三段循環：預設 → 中 → 大 → 預設', () => {
  assert.deepEqual(SCALES, ['', 'md', 'lg']);
  assert.equal(nextScale(''), 'md');
  assert.equal(nextScale('md'), 'lg');
  assert.equal(nextScale('lg'), '');
});

test('未知值回到預設（localStorage 被改壞也不會卡住）', () => {
  assert.equal(nextScale('xxx'), '');
  assert.equal(nextScale(undefined), '');
  assert.equal(nextScale(null), '');
});

test('scaleLabel 對映中文，未知值當預設', () => {
  assert.equal(scaleLabel(''), '預設');
  assert.equal(scaleLabel('md'), '中');
  assert.equal(scaleLabel('lg'), '大');
  assert.equal(scaleLabel('xxx'), '預設');
});

test('applyScale 寫入 dataset；預設時清掉屬性而非留空字串', () => {
  const root = { dataset: {} };
  applyScale(root, 'lg');
  assert.equal(root.dataset.fs, 'lg');
  applyScale(root, 'md');
  assert.equal(root.dataset.fs, 'md');
  applyScale(root, '');
  assert.equal('fs' in root.dataset, false);
});

test('applyScale 對 null root 不炸', () => {
  assert.doesNotThrow(() => applyScale(null, 'lg'));
});
