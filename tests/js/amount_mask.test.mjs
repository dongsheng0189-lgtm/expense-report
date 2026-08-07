import test from 'node:test';
import assert from 'node:assert/strict';
import { DIVISOR, maskAmount, unmaskAmount, formatMasked } from '../../app/static/js/amount_mask.js';

test('DIVISOR 是 10（改成 1 即可全系統關閉遮罩）', () => {
  assert.equal(DIVISOR, 10);
});

test('maskAmount：真值 ÷10，不四捨五入', () => {
  assert.equal(maskAmount(500), 50);
  assert.equal(maskAmount(1600), 160);
  assert.equal(maskAmount(3556), 355.6);
  assert.equal(maskAmount(-500), -50);
  assert.equal(maskAmount(1290.5), 129.05);   // 含分的舊資料不可被四捨五入
});

test('unmaskAmount：顯示值 ×10，round 到分消除浮點雜訊', () => {
  assert.equal(unmaskAmount(50), 500);
  assert.equal(unmaskAmount(355.6), 3556);
  assert.equal(unmaskAmount(-50), -500);
  assert.equal(unmaskAmount(129.05), 1290.5);
});

test('往返無損：1..100000 的整數 unmask(mask(x)) 必須完全等於 x', () => {
  for (let x = 1; x <= 100000; x += 1) {
    assert.equal(unmaskAmount(maskAmount(x)), x, `x=${x} 往返失真`);
  }
});

test('往返無損：負整數', () => {
  for (let x = -5000; x <= -1; x += 1) {
    assert.equal(unmaskAmount(maskAmount(x)), x, `x=${x} 往返失真`);
  }
});

test('空值 / 非數字一律回 null', () => {
  for (const bad of [null, undefined, '', 'abc', NaN, Infinity, -Infinity]) {
    assert.equal(maskAmount(bad), null);
    assert.equal(unmaskAmount(bad), null);
  }
});

test('formatMasked：千分位 + 固定一位小數', () => {
  assert.deepEqual(formatMasked(500), { text: '50.0', negative: false });
  assert.deepEqual(formatMasked(25000), { text: '2,500.0', negative: false });
  assert.deepEqual(formatMasked(0), { text: '0.0', negative: false });
});

test('formatMasked：負數帶 negative 旗標', () => {
  const r = formatMasked(-1250);
  assert.equal(r.text, '-125.0');
  assert.equal(r.negative, true);
});

test('formatMasked：空值回破折號', () => {
  assert.deepEqual(formatMasked(null), { text: '—', negative: false });
  assert.deepEqual(formatMasked(undefined), { text: '—', negative: false });
});

test('formatMasked：含分的值顯示時四捨五入到一位（唯讀不會被寫回，可接受）', () => {
  assert.equal(formatMasked(1290.5).text, '129.1');
});

test('formatMasked：接近零的負值不可出現 -0.0，且 text 與 negative 必須一致', () => {
  assert.deepEqual(formatMasked(-0.4), { text: '0.0', negative: false });
  assert.deepEqual(formatMasked(-0), { text: '0.0', negative: false });
  assert.deepEqual(formatMasked(0), { text: '0.0', negative: false });
  // 正常負數不受影響
  assert.deepEqual(formatMasked(-1250), { text: '-125.0', negative: true });
});
