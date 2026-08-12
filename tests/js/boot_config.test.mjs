import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyBootConfig } from '../../app/static/js/boot_config.js';

// per-device 設定從 index.html 的 #app-config 移到 /api/v1/fx 的 boot 區塊
// （HTML 帶了 per-device 狀態就不能安全進 SW 快取）。這支鎖住欄位對應，
// 避免哪天後端改鍵名而前端靜默失去暗號——那會讓整個 App 進不去，但沒有任何錯誤。

test('applyBootConfig：snake_case 對應到前端既有的欄位名', () => {
  const cfg = {};
  applyBootConfig(cfg, {
    seed_mode: true, secret_hash: 'abc', accountant_secret_hash: 'def',
    identity: { id: 1, role: 'employee' }, e2e: false, report_url: 'js/report.js',
  });
  assert.equal(cfg.seedMode, true);
  assert.equal(cfg.secretHash, 'abc');
  assert.equal(cfg.accountantSecretHash, 'def');
  assert.equal(cfg.identity.role, 'employee');
  assert.equal(cfg.e2e, false);
  assert.equal(cfg.reportUrl, 'js/report.js');
});

test('applyBootConfig：boot 缺席（離線／請求失敗）不得炸，欄位保持 null', () => {
  const cfg = {};
  applyBootConfig(cfg, undefined);
  assert.equal(cfg.secretHash, null);
  assert.equal(cfg.accountantSecretHash, null);
  assert.equal(cfg.identity, null);
  assert.equal(cfg.reportUrl, null);
  assert.equal(cfg.seedMode, false);
});

test('applyBootConfig：就地填入同一個 cfg 物件（其他模組已經拿著它的參照）', () => {
  const cfg = { keepMe: 1 };
  const out = applyBootConfig(cfg, { secret_hash: 'x' });
  assert.equal(out, cfg);
  assert.equal(cfg.keepMe, 1);
  assert.equal(cfg.secretHash, 'x');
});
