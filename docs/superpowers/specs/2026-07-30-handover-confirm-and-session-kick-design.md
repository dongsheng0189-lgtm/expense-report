# 交班/結班二次確認 + session 過期踢回計算機（設計）

日期：2026-07-30
狀態：已與使用者確認，待實作

## 背景與問題

兩個獨立的 UX/安全調整，皆屬前端行為修正，與「總表結班化」功能無耦合，各自為獨立 commit。

### 特性 A — 交班/結班需二次確認 + 移除「取消上一次」
主管 action bar 目前有三顆鍵：交班 / 結班 / 取消上一次。
- 交班/結班**按下即生效**，班別歸檔（handover）不可輕易回復，容易誤按。
- 「取消上一次」原是誤操作後的回退，但使用者決定移除（避免誤按回退、簡化 action bar）。

改法：交班/結班改為**二次確認**（confirm/cancel）才生效；移除「取消上一次」按鍵。

### 特性 B — session 過期直接踢回計算機
後端 idle gate（`app/auth/gates.py` `_idle_gate`）在閒置 > `IDLE_MAX_SECONDS`（預設 15 分）時 `session.clear()` 並回 `{"status":"session_expired"}` HTTP 401；未登入時另有 `{"status":"not_logged_in"}` 401。
但前端 6 個 fetch wrapper 只透過 `reportIfReauthRequired` / `reportIfLocationBlocked` 處理 `reauth_required` / `location_blocked`，**完全沒有 handler 處理 `session_expired` / `not_logged_in`** → 使用者停留在報表頁，畫面還在但所有資料抓不到（空白）。

改法：加中央 helper，偵測到 session 失效狀態就**硬導回 `/`（計算機/登入畫面）**，不提示。

## 設計

### 特性 A：交班/結班二次確認 + 移除取消上一次

套用範圍：**手機主管殼 + 桌面/經理兩處一致**。

沿用既有 `app/static/js/wk_modal.js` 的 `wkConfirm({title, desc, okLabel='確定', danger=false}) => Promise<boolean>`（確定→true；取消/X/背景/Esc→false），與其他刪除確認同一慣例。

**手機**（`app/static/js/manager_audit_mobile.js` `wireActionBar` + markup `app/static/js/manager_app.js:105-107`）：
- `#mb-ab-shift`（交班）/`#mb-ab-day`（結班）handler 改為：先 `if (!(await wkConfirm(...))) return;` 才呼叫 `api.auditHandover(type, SID)`。
- 移除 `#mb-ab-undo` 的事件監聽（`manager_audit_mobile.js:194-199`）。
- 移除 markup 中 `#mb-ab-undo` 按鈕（`manager_app.js:107`）。

**桌面**（`app/static/js/admin_audit.js`）：
- `#au-shift`/`#au-day` handler 同樣前置 `wkConfirm`。
- 移除 `#au-undo` 按鈕 markup（`admin_audit.js:271`）+ 其事件監聽（`admin_audit.js:285-288` 一帶）。

**確認文案**：
- 交班：title「確定要交班？」，desc「將把本班未歸班的單據歸為此交班。」
- 結班：title「確定要結班？」，desc「將結束今日營業班次並歸班。」
- okLabel「確定」，danger=false。

**後端不動**：`/audit/handover/undo` 端點與 `api.auditUndo` 保留但無 UI 入口（休眠、可逆，降低改動風險）。

### 特性 B：session 過期踢回計算機

新增 `app/static/js/session_guard.js`：

```js
// session 失效（過期/未登入）→ 硬導回計算機（登入畫面）。比照 reauth_lock.js 的 reportIfXxx 慣例。
let _kicked = false;
export function isSessionExpired(status, data) {
  return status === 401 && !!data &&
    (data.status === 'session_expired' || data.status === 'not_logged_in');
}
export function reportIfSessionExpired(status, data) {
  if (_kicked) return;
  if (isSessionExpired(status, data)) {
    _kicked = true;
    window.location.href = '/';
  }
}
```

- `_kicked` flag 防同一頁多發並行請求造成重複導向。
- Hook 進 6 個 fetch wrapper，緊接既有 `reportIfReauthRequired` 之後呼叫：
  `mb_util.js`、`admin_api.js`、`reports_api.js`、`periods_api.js`、`reconcile_api.js`、`expenses_api.js`。
- `reauth_required`（PIN 鎖，prod 現關）維持不動——它不清 session、不該踢出。

### 共同

改前端 static → **bump `app/static/sw.js` CACHE_NAME `calc-v91`→`calc-v92`**（改前端鐵律；calc-v91 為前一個 Task4 commit 所 bump）。

## 元件邊界

- `session_guard.js`：純副作用 helper，介面 `isSessionExpired(status,data)→bool`（可測純函式）、`reportIfSessionExpired(status,data)→void`（副作用）。依賴 `window.location`。與 `reauth_lock.js` / `location_block.js` 平行、互不干擾（各判各的 status）。
- fetch wrapper：僅新增一行呼叫，回傳 `{status,data}` 契約不變。
- action bar wiring：交班/結班 handler 內加一道 `await wkConfirm` 閘；移除 undo 分支。介面（`wireActionBar(barEl, {onSubtotalChange})` / `renderAudit`）簽章不變。

## 錯誤處理

- `wkConfirm` 取消 → 直接 return，不呼叫後端、不改狀態、不顯示錯誤。
- session 導向：`_kicked` 後續請求短路，不重複導向。
- 導回 `/` 為硬跳轉（`window.location.href`），不依賴 SPA router。

## 測試策略

- **特性 B（session_guard 純邏輯）** → node TDD：
  - `isSessionExpired`：401+session_expired→true、401+not_logged_in→true、401+reauth_required→false、200+任何→false、401+無 data→false。
  - `reportIfSessionExpired`：以 stub 取代 `window.location`（或注入）驗有無導向 + `_kicked` 冪等（第二次不再導）。
- **特性 A 的 wkConfirm 分支**（DOM + modal 副作用）依既有慣例（如 `capture.js`、action bar 無專屬 node 測試）靠**手動 QA + 最終 review** 把關；後端 `auditHandover` 邏輯本就有測試、不受此前端改動影響。

## 交付 / 合併

兩項為獨立 commit（可各一 commit 或合一），與「總表結班化」T1–T4 一併**等使用者同意才 push**（push 觸發 Zeabur build 部署全部 + 先前 `08194ff` DB fix）。

## 手動 QA（真機/桌面）

- A：主管手機 + 桌面，按交班/結班 → 彈確認視窗；按取消不生效、按確定才歸班；action bar 無「取消上一次」。
- B：登入後閒置 > 15 分 → 任一操作 → 直接回計算機畫面（非停在空白報表頁）；登出後直接打 API 亦導回。
