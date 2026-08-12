import { test } from 'node:test';
import assert from 'node:assert/strict';

// 2026-08-12 的 log：員工每切一次分頁就重抓一輪，其中 /expenses/categories（3KB、
// 內容幾乎不變）被重複抓。伺服器只花 11~32ms，但門市 4G 上每次都是一趟幾百 ms 的往返。
// 分類清單在同一次頁面生命週期內只抓一次就夠（改了分類要重開 App 才生效，已知取捨）。

function stubFetch(responses) {
  const calls = [];
  globalThis.fetch = async (url) => {
    calls.push(url);
    const r = responses.shift();
    return { status: r.status, json: async () => r.body };
  };
  return calls;
}

// 每個 test 各拿一份新的模組實例（module-level 快取才不會互相污染）
let n = 0;
const freshApi = () => import(`../../app/static/js/expenses_api.js?t=${n += 1}`);

test('listCategories：同一頁只打一次網路，第二次直接用同一份結果', async () => {
  const calls = stubFetch([{ status: 200, body: { categories: [{ id: 1, name: '特支' }] } }]);
  const { listCategories } = await freshApi();
  const a = await listCategories();
  const b = await listCategories();
  assert.equal(calls.length, 1);
  assert.deepEqual(b.data, a.data);
  assert.equal(a.status, 200);
});

test('listCategories：併發呼叫也只打一次（不是靠先後順序擋）', async () => {
  const calls = stubFetch([{ status: 200, body: { categories: [] } }]);
  const { listCategories } = await freshApi();
  await Promise.all([listCategories(), listCategories(), listCategories()]);
  assert.equal(calls.length, 1);
});

test('listCategories：非 200 不進快取，下次要重抓（不能把失敗記一輩子）', async () => {
  const calls = stubFetch([
    { status: 500, body: {} },
    { status: 200, body: { categories: [{ id: 9, name: '誤差' }] } },
  ]);
  const { listCategories } = await freshApi();
  assert.equal((await listCategories()).status, 500);
  const second = await listCategories();
  assert.equal(calls.length, 2);
  assert.deepEqual(second.data.categories, [{ id: 9, name: '誤差' }]);
});

test('listCategories：連線異常（fetch 拋錯）也不進快取', async () => {
  let calls = 0;
  globalThis.fetch = async () => { calls += 1; throw new Error('offline'); };
  const { listCategories } = await freshApi();
  await assert.rejects(listCategories());
  await assert.rejects(listCategories());
  assert.equal(calls, 2);
});
