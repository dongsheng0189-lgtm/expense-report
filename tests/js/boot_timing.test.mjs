import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildBootTiming } from '../../app/static/js/boot_timing.js';

// 2026-08-12：「按 icon 到看見計算機」體感 5 秒，但 origin 端每個請求都只有 20~30ms
// ⇒ 時間全在客戶端。伺服器 access log 只有「秒」的解析度，推論不出 SW 開機/JS 解析各佔多少。
// 這支鎖住送回伺服器的觀測欄位（真正的量測靠瀏覽器 Navigation Timing）。

const NAV = {
  type: 'navigate',
  fetchStart: 10,
  workerStart: 1210,   // SW 冷啟動：這個減 fetchStart 就是「等 SW 開機」的時間
  responseStart: 1700,
  responseEnd: 1740,
  domContentLoadedEventEnd: 2600,
  loadEventEnd: 3100,
};
const PAINTS = [
  { name: 'first-paint', startTime: 1900 },
  { name: 'first-contentful-paint', startTime: 1950.4 },
];

test('buildBootTiming：sw ＝ workerStart − fetchStart（等 SW 開機的時間）', () => {
  assert.equal(buildBootTiming(NAV, PAINTS).sw, 1200);
});

test('buildBootTiming：其餘欄位取自導覽起點的累計毫秒、四捨五入成整數', () => {
  const t = buildBootTiming(NAV, PAINTS);
  assert.equal(t.type, 'navigate');
  assert.equal(t.ttfb, 1700);
  assert.equal(t.html, 1740);
  assert.equal(t.fcp, 1950);
  assert.equal(t.dcl, 2600);
  assert.equal(t.load, 3100);
});

test('buildBootTiming：沒有 SW 參與時 workerStart 為 0 → sw 回 null（不是 0，別誤讀成「很快」）', () => {
  assert.equal(buildBootTiming({ ...NAV, workerStart: 0 }, PAINTS).sw, null);
});

test('buildBootTiming：沒有 paint entry 也要能回報（fcp 為 null）', () => {
  assert.equal(buildBootTiming(NAV, []).fcp, null);
});

test('buildBootTiming：拿不到 navigation entry 就回 null（不送空資料）', () => {
  assert.equal(buildBootTiming(undefined, PAINTS), null);
  assert.equal(buildBootTiming(null), null);
});

test('buildBootTiming：尚未發生的事件（值為 0）回 null，不會謊報成 0ms', () => {
  const t = buildBootTiming({ ...NAV, loadEventEnd: 0 }, PAINTS);
  assert.equal(t.load, null);
});
