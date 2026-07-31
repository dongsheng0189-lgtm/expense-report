# 密碼連續錯 5 次→登入鎖死（只有經理能解）＋ 移除推播 UI 設計

日期：2026-07-31
狀態：設計已與使用者確認，待寫 plan

## 問題

目前登入鎖定是**限時自動解**：同一「裝置+IP」連續錯 5 次（10 分鐘窗）→ 鎖 `LOGIN_LOCK_SECONDS`（預設 1800 秒＝30 分）、時間到自動解，並用指數退避 `*2^(lock_count-1)` 加長。使用者要改成：**連續錯 5 次就鎖死、不自動解、只有經理能手動解鎖**。

另外，推播（Web Push）目前唯一用途是「鎖定時通知經理」；使用者覺得**多此一舉**（經理本來就會看資安 tab），要**移除推播選項**。

## 目標與非目標

**目標**
1. 連續錯 5 次 → **永久鎖定**該「裝置+IP」，不因時間經過自動解；**只有經理（super_admin）能經資安 tab 解鎖**。
2. 鎖定時**不再發推播**（仍寫資安事件，經理照樣在資安 tab 看得到）。
3. **移除前端推播 UI**（資安 tab 的推播開關）。

**非目標（維持不變）**
- 觸發門檻**維持 5 次**、沿用現有「10 分鐘窗累計」。
- **裝置本身核准狀態不動**（不撤銷 Device）；鎖的是「登入嘗試」，不是把裝置踢掉。經理若要更狠仍可用既有「封鎖裝置」。
- 經理解鎖沿用既有端點 `/admin/security/locks/<id>/unlock`（刪除鎖定列）與「封鎖裝置」`/block-device`。
- 後端推播程式（`/admin/push/*` 端點、`app/push/webpush.py`、`PushSubscription` 表、`push_subscribe.js`）**保留但休眠**（不接 UI、不再被呼叫），日後可恢復。VAPID 環境變數使用者可自行移除，留著也無害（無 UI 訂閱、也不再送）。

## 設計

### A. 鎖定改為「永久、只有經理能解」（`app/security/lockout.py`）

核心：把 `LoginLock.locked_until` 從「到期時間」重新詮釋為「**鎖定標記**」——**存在即代表鎖定，不看時間過了沒**。免改資料庫結構。

- **`record_failure`**：達 `LOGIN_MAX_FAILS`（5）時：
  - 設 `row.locked_until = now`（僅作「鎖定於此時」的標記，供顯示）。
  - **移除指數退避**：不再算 `lock_secs * 2^(lock_count-1)`；`lock_count` 欄位可保留（記累計被鎖次數）但不影響鎖定時長。
  - 仍寫 `SecurityEvent(event_type="login_lockout")`（訊息去掉「X 分鐘」字樣，改「已鎖定，需經理解鎖」）。
  - **拿掉 `notify_lockout(detail)` 呼叫**（見 B）。
  - `window_start=None`、`fail_count=0`（同現行，重置窗）。
- **`check_locked(key)`**：改成**只要 `row.locked_until is not None` 就回鎖定**（回傳該標記時間，非 None 即可；**不再和 `now` 比較**）。呼叫端（`app/auth/routes.py:106,175`）只判斷 `is not None`，故相容。
- **TOCTOU 短路**（`record_failure` 內「已鎖定則不重複累加/觸發」）：改成「`locked_until is not None` 就短路」（不看時間）。
- **`clear_attempts`**（成功登入清除）：不變——但鎖死狀態下請求會在 `check_locked` 就被擋下 429、根本進不到 verify 成功路徑，所以只有「未鎖時成功登入」才會清。符合預期。
- **解鎖唯一途徑**：經理資安 tab「解鎖」→ 既有 `/admin/security/locks/<id>/unlock`（刪除該 `LoginLock` 列）→ `check_locked` 回 None → 解開。

### B. 鎖定時不再發推播（`app/security/lockout.py`）

- 移除 `record_failure` 尾端 `just_locked` 時的 `from app.push.webpush import notify_lockout; notify_lockout(detail)` 區塊。
- **仍寫 SecurityEvent**，經理在資安 tab 的「資安事件」與「目前鎖定中」都看得到。

### C. 移除推播 UI（`app/static/js/admin_security.js`）+ 鎖定顯示調整

- **移除推播卡**：拿掉「推播通知」開關那塊 UI（現 `admin_security.js` 約 line 69–72 的 card + line 102 起的 `#sec-push-toggle` 處理）與檔頭 `import { getPushState, enablePush, disablePush } from './push_subscribe.js'`（line 10）。`push_subscribe.js` 檔案保留（休眠）。
- **鎖定列顯示**：現行顯示「鎖到 {到期時間}（剩 {mins} 分・第 {lock_count} 次）」（line 28 `remainingMinutes`、line 34）。永久鎖後「剩 X 分／到期」無意義，改顯示「**鎖定中・需經理解鎖**」（可附鎖定時間，如「鎖定於 07/31 14:20・需經理解鎖」）。移除 `remainingMinutes` 相關計算。
- 後端 `/admin/security/overview` 的 `active_locks` 欄位（`locked_until/lock_count/fail_count`）**不需改結構**；前端只是改「怎麼呈現」。（`locked_until` 現在語意＝鎖定時間點。）

### D. 使用者面訊息（`app/auth/routes.py`）

- `check_locked` 命中時回 429，現訊息「嘗試過多，請 **30 分鐘後**再試」（line 107、176）含錯誤的時間承諾，改為**不帶時間**的中性訊息，例如「嘗試過多，暫時無法使用」（維持偽裝、不明示「找經理解鎖」以免揭露機制；經理端才看得到鎖定詳情）。

## 取捨（使用者已確認接受）

- 合法員工手滑錯 5 次 → **會被永久鎖死、非得經理解鎖**才能再用。經理不在時該員工進不了。這正是「只有經理能解」的代價，使用者接受。
- 不再有推播即時提醒；經理需**主動看資安 tab**才知道有鎖定（本來就會看，且推播被判為多此一舉）。

## 測試

- `tests/`（登入鎖定相關，如 `test_login_lockout*.py` / `test_auth_*`）：
  - 錯 5 次 → `check_locked` 回非 None（鎖定）。
  - **鎖定後「時間經過」不解**（不再有自動到期）——移除/改寫任何「等 30 分自動解」的斷言。
  - 經理 `/admin/security/locks/<id>/unlock` 後 → `check_locked` 回 None（解開）。
  - `record_failure` 達門檻**不呼叫** `notify_lockout`（可 monkeypatch 斷言未被呼叫）。
  - 仍寫一筆 `SecurityEvent(login_lockout)`。
- 前端 `node --test`：確認 `admin_security.js` 無語法問題、無殘留 push 引用（`grep` 佐證）。

## 影響檔案

- `app/security/lockout.py`：永久鎖（`record_failure`/`check_locked`/TOCTOU 短路）、移除退避、移除 `notify_lockout` 呼叫、SecurityEvent 文案。
- `app/auth/routes.py`：429 訊息去掉「30 分鐘」。
- `app/static/js/admin_security.js`：移除推播 UI + 鎖定列顯示改「需經理解鎖」。
- `app/static/sw.js`：bump CACHE_NAME（動前端）。
- 對應測試更新。

## 保留不動

- 後端推播模組與端點（休眠）、`push_subscribe.js`、`PushSubscription` 表、VAPID 設定讀取。
- 裝置核准/撤銷、經理資安 tab 的解鎖/封鎖裝置端點與流程。
- 觸發門檻 5、10 分鐘窗累計邏輯。
