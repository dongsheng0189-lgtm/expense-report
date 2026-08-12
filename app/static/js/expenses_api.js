import { reportIfLocationBlocked } from './location_block.js';
import { reportIfReauthRequired } from './reauth_lock.js';
import { reportIfSessionExpired } from './session_guard.js';
import { reportIfDeviceRevoked } from './device_gate.js';

async function jsonFetch(url, opts) {
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  reportIfLocationBlocked(res.status, data);
  reportIfReauthRequired(res.status, data);
  reportIfSessionExpired(res.status, data);
  reportIfDeviceRevoked(res.status, data);
  return { status: res.status, data };
}
export const captureUpload = (image) => jsonFetch('/expenses', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ image }),
});
export const listPending = () => jsonFetch('/expenses/pending');
// 分類清單同一次頁面生命週期只抓一次：內容幾乎不變（74 項的種子資料），但原本每切一次
// 分頁就重抓，門市 4G 上每次都是一趟幾百 ms 的往返。快取的是 promise，所以併發呼叫也只
// 會發一個請求。⚠️ 取捨：會計改了分類之後，其他人要重開 App 才看得到新的。
// 失敗（非 200 或連線異常）一律不留快取，否則一次網路抖動會讓整頁的分類壞到重開為止。
let _categoriesPromise = null;
export const listCategories = () => {
  if (!_categoriesPromise) {
    _categoriesPromise = jsonFetch('/expenses/categories')
      .then((res) => {
        if (res.status !== 200) _categoriesPromise = null;
        return res;
      })
      .catch((err) => { _categoriesPromise = null; throw err; });
  }
  return _categoriesPromise;
};
export const patchExpense = (id, patch) => jsonFetch(`/expenses/${id}`, {
  method: 'PATCH', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(patch),
});
export const submitExpense = (id) => jsonFetch(`/expenses/${id}/submit`, { method: 'POST' });
export const reocrExpense = (id) => jsonFetch(`/expenses/${id}/reocr`, { method: 'POST' });
export const discardExpense = (id) => jsonFetch(`/expenses/${id}`, { method: 'DELETE' });
export const noReceipt = (payload) => jsonFetch('/expenses/no-receipt', {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(payload),
});
export const getExpenseLogs = (id) => jsonFetch(`/expenses/${id}/logs`);
export const listSubmitted = () => jsonFetch('/expenses/submitted');
