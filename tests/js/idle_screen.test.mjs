import { test } from 'node:test';
import assert from 'node:assert/strict';
import { shouldForceReload, resumeOrReload } from '../../app/static/js/idle_screen.js';

// 2026-08-12：回到 App 看到的是全黑畫面、要先點一下才會問 session，過期再整頁重導。
// 改成回前景自動判斷；離開時間已超過 session 時效就直接重載，連問都不必問。

test('shouldForceReload：一般角色離開 15 分以上＝必然過期', () => {
  assert.equal(shouldForceReload(15 * 60 * 1000, 'employee'), true);
  assert.equal(shouldForceReload(15 * 60 * 1000 - 1, 'employee'), false);
});

test('shouldForceReload：會計是 30 分', () => {
  assert.equal(shouldForceReload(20 * 60 * 1000, 'accountant'), false);
  assert.equal(shouldForceReload(30 * 60 * 1000, 'accountant'), true);
});

test('shouldForceReload：時鐘倒退（負值）保守當成過期', () => {
  assert.equal(shouldForceReload(-1000, 'employee'), true);
});

test('resumeOrReload：超過時效 → 不打任何請求就導向 /', async () => {
  let called = 0;
  const loc = { href: '/somewhere' };
  const r = await resumeOrReload(60 * 60 * 1000, 'employee', {
    fetch: async () => { called += 1; return { status: 200, json: async () => ({}) }; },
    location: loc,
  });
  assert.equal(r, 'reload');
  assert.equal(called, 0);          // 這是本 task 的重點：最常見的路徑零請求
  assert.equal(loc.href, '/');
});

test('resumeOrReload：未超過時效且 session 還在 → 續用，只問一次', async () => {
  let called = 0;
  const loc = { href: '/x' };
  const r = await resumeOrReload(1000, 'employee', {
    fetch: async () => { called += 1; return { status: 200, json: async () => ({ status: 'ok' }) }; },
    location: loc,
  });
  assert.equal(r, 'resume');
  assert.equal(called, 1);
  assert.equal(loc.href, '/x');     // 沒有導覽
});

test('resumeOrReload：未超過時效但 session 已失效 → 導向 /', async () => {
  const loc = { href: '/x' };
  const r = await resumeOrReload(1000, 'employee', {
    fetch: async () => ({ status: 401, json: async () => ({}) }),
    location: loc,
  });
  assert.equal(r, 'reload');
  assert.equal(loc.href, '/');
});

test('resumeOrReload：網路失敗 → 不導覽也不續用（黑幕留著可再試）', async () => {
  const loc = { href: '/x' };
  const r = await resumeOrReload(1000, 'employee', {
    fetch: async () => { throw new Error('offline'); },
    location: loc,
  });
  assert.equal(r, 'retry');
  assert.equal(loc.href, '/x');
});

// ⚠️ 安全性回歸（2026-08-12 真機踩到）：把回前景改成「自動判斷」時，連「session 還在」
// 那條也一起自動掀掉黑幕 → 按 power 鎖屏再打開，黑色閃一下就露出主管畫面，把關等於消失。
// 回到前景**唯一**能自動做的事是「已必然過期 → 回計算機」；其餘一律留著黑幕等使用者主動點。
test('visibleAction：離開超過時效 → 自動回計算機', async () => {
  const { visibleAction } = await import('../../app/static/js/idle_screen.js');
  assert.equal(visibleAction(60 * 60 * 1000, 'employee'), 'reload');
});

test('visibleAction：session 還在也不准自動掀黑幕（要使用者自己點）', async () => {
  const { visibleAction } = await import('../../app/static/js/idle_screen.js');
  assert.equal(visibleAction(1000, 'employee'), 'stay-blanked');
  assert.equal(visibleAction(0, 'employee'), 'stay-blanked');
  assert.equal(visibleAction(5 * 60 * 1000, 'accountant'), 'stay-blanked');
});

// 2026-08-12 真機：離開超過 15 分鐘回來，卻還是要點一下才回計算機。
// 原因是計時基準用「最後一次進背景」——中途喚醒手機看一眼（沒點黑幕、又鎖回去）就會把
// 那個時刻洗掉、計時重來。基準必須是「最後一次真正活動」（與伺服器閒置閘同一個基準）。
test('decideOnVisible：沒蓋黑幕時什麼都不做', async () => {
  const { decideOnVisible } = await import('../../app/static/js/idle_screen.js');
  assert.equal(decideOnVisible({ blanked: false, lastActiveAt: 0, now: 9e9, role: 'employee' }), 'noop');
});

test('decideOnVisible：從最後一次活動算已超過時效 → 自動回計算機', async () => {
  const { decideOnVisible } = await import('../../app/static/js/idle_screen.js');
  assert.equal(decideOnVisible({
    blanked: true, lastActiveAt: 1_000_000, now: 1_000_000 + 16 * 60 * 1000, role: 'employee',
  }), 'reload');
});

test('decideOnVisible：中途喚醒（無互動）不影響判定——基準是活動不是進背景', async () => {
  const { decideOnVisible } = await import('../../app/static/js/idle_screen.js');
  // 最後一次活動在 T0；使用者在 T0+5 分喚醒看一眼沒互動、又鎖回去；T0+40 分才真的回來。
  // 只要基準是 lastActiveAt，中間那次喚醒完全不改變結果。
  const T0 = 1_000_000;
  assert.equal(decideOnVisible({ blanked: true, lastActiveAt: T0, now: T0 + 5 * 60 * 1000, role: 'employee' }), 'stay-blanked');
  assert.equal(decideOnVisible({ blanked: true, lastActiveAt: T0, now: T0 + 40 * 60 * 1000, role: 'employee' }), 'reload');
});

test('decideOnVisible：還在時效內 → 留黑幕等使用者點（把關不得自動化）', async () => {
  const { decideOnVisible } = await import('../../app/static/js/idle_screen.js');
  assert.equal(decideOnVisible({
    blanked: true, lastActiveAt: 1_000_000, now: 1_000_000 + 60 * 1000, role: 'employee',
  }), 'stay-blanked');
});
